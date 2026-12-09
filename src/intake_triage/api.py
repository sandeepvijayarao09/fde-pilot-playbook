"""FastAPI service: intake -> triage -> reviewer inbox, with server-side timing for the time study."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .store import Store
from .taxonomy import QUEUES
from .triage import Triager


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    source: str = "web"


class ReviewIn(BaseModel):
    message_id: int
    reviewer: str = Field(min_length=1, max_length=80)
    mode: Literal["manual", "assisted"]
    final_queue: str
    final_urgency: Literal["urgent", "normal"]
    open_token: float  # server time returned by GET /api/messages/{id}
    decision_id: int | None = None
    note: str = ""


class FeedbackIn(BaseModel):
    kind: Literal["model_failure", "user_feedback", "workflow_gap"]
    note: str = Field(min_length=1, max_length=4000)
    message_id: int | None = None


def create_app(store: Store, triager: Triager, web_dist: Path | None = None) -> FastAPI:
    app = FastAPI(title="Intake Triage", version="0.1.0")

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "engine": triager.name}

    @app.get("/api/queues")
    def queues():
        return {"queues": QUEUES, "urgency": ["urgent", "normal"]}

    @app.post("/api/messages")
    def add_message(m: MessageIn):
        mid = store.add_message(m.text, m.source)
        r = triager.triage(m.text)
        did = store.add_decision(mid, r)
        return {"message_id": mid, "decision_id": did, "decision": r.to_dict()}

    @app.get("/api/inbox")
    def inbox(limit: int = 50):
        return {"items": store.inbox(limit)}

    @app.get("/api/messages/{mid}")
    def open_message(mid: int, mode: Literal["manual", "assisted"] = "assisted"):
        msg = store.get_message(mid)
        if not msg:
            raise HTTPException(404, "no such message")
        item = next((i for i in store.inbox(10_000) if i["id"] == mid), None)
        out = {"id": mid, "text": msg["text"], "mode": mode, "open_token": time.time()}
        if mode == "assisted" and item and item.get("decision_id"):
            out["suggestion"] = {k: item[k] for k in ("decision_id", "queue", "urgency", "summary",
                                                      "confidence", "needs_human", "reason")}
        return out

    @app.post("/api/reviews")
    def review(r: ReviewIn):
        if r.final_queue not in QUEUES:
            raise HTTPException(422, "unknown queue")
        if not store.get_message(r.message_id):
            raise HTTPException(404, "no such message")
        now = time.time()
        if not (now - 3600 * 8 <= r.open_token <= now):
            raise HTTPException(422, "stale or invalid open_token")
        rid = store.add_review(r.message_id, r.reviewer, r.mode, r.final_queue, r.final_urgency,
                               opened_at=r.open_token, submitted_at=now,
                               decision_id=r.decision_id if r.mode == "assisted" else None, note=r.note)
        return {"review_id": rid, "duration_s": round(now - r.open_token, 3)}

    @app.post("/api/feedback")
    def feedback(f: FeedbackIn):
        return {"feedback_id": store.add_feedback(f.kind, f.note, f.message_id)}

    @app.get("/api/feedback")
    def list_feedback():
        return {"items": store.feedback()}

    @app.get("/api/time-study")
    def time_study():
        return store.time_study()

    if web_dist and (web_dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")

        @app.get("/")
        def index():
            return FileResponse(web_dist / "index.html")

    return app
