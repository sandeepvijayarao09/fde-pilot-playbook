"""`triage` CLI: download data, run offline evals, serve the app, print the time study, run the demo."""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from . import data, evaluate
from .store import Store
from .triage import make_triager

SAMPLE_TRAIN = Path("data/sample_train.jsonl")
SAMPLE_TEST = Path("data/sample_test.jsonl")


def _train_items(full: bool):
    if full:
        return data.load(data.download("train"))
    return data.load(SAMPLE_TRAIN)


def cmd_download(a):
    for split in ("train", "test"):
        p = data.download(split)
        print(f"{split}: {sum(1 for _ in p.open())} rows -> {p}")


def cmd_make_sample(a):
    """Write the small committed samples used by tests, CI and the demo."""
    tr = data.load(data.download("train"))
    te = data.load(data.download("test"))
    for items, n, path in ((tr, a.train_n, SAMPLE_TRAIN), (te, a.test_n, SAMPLE_TEST)):
        s = data.stratified_sample(items, n, seed=a.seed, key="intent")
        path.write_text("".join(json.dumps({"id": i.id, "text": i.text, "intent": i.intent}) + "\n" for i in s))
        print(f"{len(s)} -> {path}")


def cmd_eval(a):
    if a.sample:
        test = data.load(SAMPLE_TEST)
    else:
        full = data.load(data.download("test"))
        if a.exclude_from:
            seen = set()
            for tag in a.exclude_from:
                for line in (Path(a.results) / tag / "predictions.jsonl").read_text().splitlines():
                    seen.add(json.loads(line)["id"])
            full = [i for i in full if i.id not in seen]
        test = full if a.n <= 0 or a.n >= len(full) else data.stratified_sample(full, a.n, seed=a.seed)
    trainer = _train_items(full=not a.sample) if a.engine == "tfidf" else None
    if trainer and a.train_per_intent:
        trainer = data.per_intent_sample(trainer, a.train_per_intent, seed=a.seed)
    t = make_triager(a.engine, trainer, a.min_confidence, prompt=a.prompt)
    is_llm = a.engine.startswith(("anthropic", "claude", "openai"))
    eng_tag = a.engine.replace(":", "-") + (f"-{a.prompt}" if is_llm else "")
    tag = a.tag or f"{eng_tag}{'-sample' if a.sample else f'-n{a.n}-s{a.seed}'}"
    if a.exclude_from and not a.tag:
        tag += "-heldout"
    if a.train_per_intent and not a.tag:
        tag += f"-k{a.train_per_intent}"
    out = Path(a.results) / tag
    preds = evaluate.run(t, test, out, workers=a.workers)
    usage = getattr(getattr(t, "backend", None), "usage", None)
    old = out / "metrics.json"
    if usage and not usage["calls"] and old.exists():  # rescoring cached predictions: keep the original usage
        usage = json.loads(old.read_text()).get("usage")
    m = evaluate.save(out, preds, {**({"usage": usage} if usage else {}), "engine": a.engine, "tag": tag, "seed": a.seed,
                                   "prompt": a.prompt if is_llm else None, "excluded_from": a.exclude_from,
                                   "train_size": len(trainer) if trainer else 0})
    brief = {k: m[k] for k in ("n", "queue_accuracy", "queue_macro_f1", "urgent_recall", "urgent_precision",
                               "no_answer_rate", "latency_ms_p50", "total_cost_usd")}
    if usage:
        brief["usage"] = usage
    print(json.dumps(brief, indent=2))
    if is_llm and preds and m["no_answer_rate"] == 1:
        sys.exit(f"every item failed, so these scores mean nothing. First reason: {preds[0]['reason']}")
    print(f"-> {out}/metrics.json")


def cmd_compare(a):
    rows = {}
    for tag in a.tags:
        rows[tag] = json.loads((Path(a.results) / tag / "metrics.json").read_text())
    table = evaluate.compare_table(rows)
    print(table)
    if a.out:
        Path(a.out).write_text(table + "\n")


def cmd_paired(a):
    def load_preds(tag):
        return [json.loads(x) for x in (Path(a.results) / tag / "predictions.jsonl").read_text().splitlines()]
    print(json.dumps(evaluate.paired(load_preds(a.a), load_preds(a.b)), indent=2))


def cmd_serve(a):
    import uvicorn

    from .api import create_app
    trainer = _train_items(full=a.full_train) if a.engine == "tfidf" else None
    app = create_app(Store(a.db), make_triager(a.engine, trainer, a.min_confidence, prompt=a.prompt), Path(a.web_dist))
    uvicorn.run(app, host="127.0.0.1", port=a.port)


def cmd_time_study(a):
    print(json.dumps(Store(a.db).time_study(), indent=2))


def cmd_demo(a):
    """Tiny end-to-end run on committed samples, no network and no LLM calls.

    1) offline eval of keyword rules vs TF-IDF; 2) the API: intake -> triage -> inbox ->
    manual and assisted reviews -> feedback -> time-study summary. The review timings in the demo
    come from a scripted client, so they test the plumbing and are NOT a time-saved measurement.
    """
    from fastapi.testclient import TestClient

    from .api import create_app

    train, test = data.load(SAMPLE_TRAIN), data.load(SAMPLE_TEST)
    out_root = Path(a.out)
    rows = {}
    for eng in ("keyword", "tfidf"):
        t = make_triager(eng, train)
        pred_file = out_root / eng / "predictions.jsonl"
        if pred_file.exists():
            pred_file.unlink()  # the demo always recomputes
        preds = evaluate.run(t, test, out_root / eng)
        rows[eng] = evaluate.save(out_root / eng, preds, {"engine": eng})
    print(evaluate.compare_table(rows))

    db = out_root / "demo.db"
    if db.exists():
        db.unlink()
    store = Store(db)
    client = TestClient(create_app(store, make_triager("tfidf", train)))
    rng = random.Random(0)
    picks = rng.sample(test, 6)
    ids = []
    for it in picks:
        r = client.post("/api/messages", json={"text": it.text}).json()
        ids.append((r["message_id"], it))
    inbox = client.get("/api/inbox").json()["items"]
    print(f"inbox: {len(inbox)} items, first is urgency={inbox[0]['urgency']}")
    for k, (mid, it) in enumerate(ids):
        mode = "manual" if k % 2 == 0 else "assisted"
        opened = client.get(f"/api/messages/{mid}", params={"mode": mode}).json()
        assert ("suggestion" in opened) == (mode == "assisted")
        body = {"message_id": mid, "reviewer": "demo-script", "mode": mode, "final_queue": it.queue,
                "final_urgency": it.urgency, "open_token": opened["open_token"],
                "decision_id": opened.get("suggestion", {}).get("decision_id")}
        rr = client.post("/api/reviews", json=body)
        assert rr.status_code == 200, rr.text
    client.post("/api/feedback", json={"kind": "model_failure", "note": "demo: example failure note",
                                       "message_id": ids[0][0]})
    ts = client.get("/api/time-study").json()
    print("time-study plumbing (scripted reviewer, not a measurement):",
          json.dumps({m: {"n": ts[m]["n"], "suggestion_accept_rate": ts[m]["suggestion_accept_rate"]}
                      for m in ("manual", "assisted")}))
    assert ts["manual"]["n"] == 3 and ts["assisted"]["n"] == 3
    assert len(client.get("/api/inbox").json()["items"]) == 0
    print("demo OK")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="triage")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download").set_defaults(fn=cmd_download)
    s = sub.add_parser("make-sample")
    s.add_argument("--train-n", type=int, default=1540)
    s.add_argument("--test-n", type=int, default=154)
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_make_sample)
    e = sub.add_parser("eval")
    e.add_argument("--engine", default="keyword", help="keyword | tfidf | anthropic[:model] (API) | claude[:model] (CLI login) | openai[:model]")
    e.add_argument("--n", type=int, default=300)
    e.add_argument("--seed", type=int, default=0)
    e.add_argument("--sample", action="store_true", help="use the committed small sample (offline)")
    e.add_argument("--workers", type=int, default=1)
    e.add_argument("--min-confidence", type=float, default=0.0)
    e.add_argument("--train-per-intent", type=int, default=0,
                   help="tfidf only: train on k labelled examples per intent (cold-start curve)")
    e.add_argument("--tag")
    e.add_argument("--prompt", default="v2", choices=["v1", "v2"], help="LLM engines: prompt version")
    e.add_argument("--exclude-from", nargs="*", default=[], help="skip item ids used by these result tags")
    e.add_argument("--results", default="results/runs")
    e.set_defaults(fn=cmd_eval)
    c = sub.add_parser("compare")
    c.add_argument("tags", nargs="+")
    c.add_argument("--results", default="results/runs")
    c.add_argument("--out")
    c.set_defaults(fn=cmd_compare)
    pr = sub.add_parser("paired", help="paired comparison of two runs on shared items (McNemar)")
    pr.add_argument("a")
    pr.add_argument("b")
    pr.add_argument("--results", default="results/runs")
    pr.set_defaults(fn=cmd_paired)
    v = sub.add_parser("serve")
    v.add_argument("--engine", default="tfidf")
    v.add_argument("--full-train", action="store_true")
    v.add_argument("--min-confidence", type=float, default=0.6)
    v.add_argument("--db", default="triage.db")
    v.add_argument("--port", type=int, default=8793)
    v.add_argument("--web-dist", default="web/dist")
    v.add_argument("--prompt", default="v2", choices=["v1", "v2"])
    v.set_defaults(fn=cmd_serve)
    t = sub.add_parser("time-study")
    t.add_argument("--db", default="triage.db")
    t.set_defaults(fn=cmd_time_study)
    d = sub.add_parser("demo")
    d.add_argument("--out", default="runs/demo")
    d.set_defaults(fn=cmd_demo)
    a = p.parse_args(argv)
    a.fn(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
