"""SQLite store: intake messages, model decisions, human reviews (with timing) and feedback.

Reviews carry a `mode`: "manual" (the reviewer sees no suggestion; this is the baseline) or
"assisted" (the reviewer sees the model's suggestion). Each review records how long the reviewer
spent from opening the item to submitting it, which is what the before/after time study reads.
"""
from __future__ import annotations

import sqlite3
import statistics
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, source TEXT DEFAULT 'web',
  gold_queue TEXT, gold_urgency TEXT, received_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL REFERENCES messages(id), engine TEXT,
  queue TEXT, urgency TEXT, summary TEXT, confidence REAL, needs_human INTEGER, reason TEXT,
  latency_ms REAL, cost_usd REAL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL REFERENCES messages(id), decision_id INTEGER,
  reviewer TEXT NOT NULL, mode TEXT NOT NULL CHECK (mode IN ('manual','assisted')),
  final_queue TEXT NOT NULL, final_urgency TEXT NOT NULL, accepted INTEGER, note TEXT,
  opened_at REAL NOT NULL, submitted_at REAL NOT NULL, duration_s REAL NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY, message_id INTEGER, kind TEXT NOT NULL, note TEXT NOT NULL, created_at REAL NOT NULL);
"""


class Store:
    def __init__(self, path: str | Path = "triage.db"):
        self.path = str(path)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _x(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # messages + decisions
    def add_message(self, text: str, source: str = "web", gold_queue: str | None = None,
                    gold_urgency: str | None = None) -> int:
        return self._x("INSERT INTO messages(text,source,gold_queue,gold_urgency,received_at) VALUES (?,?,?,?,?)",
                       (text, source, gold_queue, gold_urgency, time.time())).lastrowid

    def add_decision(self, message_id: int, r) -> int:
        return self._x(
            "INSERT INTO decisions(message_id,engine,queue,urgency,summary,confidence,needs_human,reason,"
            "latency_ms,cost_usd,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (message_id, r.engine, r.queue, r.urgency, r.summary, r.confidence, int(r.needs_human), r.reason,
             r.latency_ms, r.cost_usd, time.time())).lastrowid

    def inbox(self, limit: int = 50) -> list[dict]:
        """Unreviewed messages, urgent first, then oldest first, with their latest decision."""
        return self._rows(
            """SELECT m.id, m.text, m.received_at, d.id AS decision_id, d.engine, d.queue, d.urgency,
                      d.summary, d.confidence, d.needs_human, d.reason
               FROM messages m
               LEFT JOIN decisions d ON d.id = (SELECT max(id) FROM decisions WHERE message_id = m.id)
               WHERE NOT EXISTS (SELECT 1 FROM reviews r WHERE r.message_id = m.id)
               ORDER BY (d.urgency = 'urgent') DESC, m.received_at ASC LIMIT ?""", (limit,))

    def get_message(self, mid: int) -> dict | None:
        rows = self._rows("SELECT * FROM messages WHERE id=?", (mid,))
        return rows[0] if rows else None

    # reviews
    def add_review(self, message_id: int, reviewer: str, mode: str, final_queue: str, final_urgency: str,
                   opened_at: float, submitted_at: float, decision_id: int | None = None,
                   note: str = "") -> int:
        if mode not in ("manual", "assisted"):
            raise ValueError("mode must be manual or assisted")
        if submitted_at < opened_at:
            raise ValueError("submitted before opened")
        accepted = None
        if decision_id is not None:
            d = self._rows("SELECT queue, urgency FROM decisions WHERE id=?", (decision_id,))
            if d:
                accepted = int(d[0]["queue"] == final_queue and d[0]["urgency"] == final_urgency)
        return self._x(
            "INSERT INTO reviews(message_id,decision_id,reviewer,mode,final_queue,final_urgency,accepted,note,"
            "opened_at,submitted_at,duration_s) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (message_id, decision_id, reviewer, mode, final_queue, final_urgency, accepted, note,
             opened_at, submitted_at, submitted_at - opened_at)).lastrowid

    def add_feedback(self, kind: str, note: str, message_id: int | None = None) -> int:
        return self._x("INSERT INTO feedback(message_id,kind,note,created_at) VALUES (?,?,?,?)",
                       (message_id, kind, note, time.time())).lastrowid

    def feedback(self) -> list[dict]:
        return self._rows("SELECT * FROM feedback ORDER BY id DESC")

    # time study
    def time_study(self) -> dict:
        """Before/after summary from real reviews. Empty modes report n=0 (never imputed)."""
        out: dict = {}
        for mode in ("manual", "assisted"):
            rows = self._rows(
                """SELECT r.duration_s, r.final_queue, r.final_urgency, m.gold_queue, m.gold_urgency, r.accepted
                   FROM reviews r JOIN messages m ON m.id = r.message_id WHERE r.mode=?""", (mode,))
            durs = [r["duration_s"] for r in rows]
            gold = [r for r in rows if r["gold_queue"]]
            acc = [r for r in rows if r["accepted"] is not None]
            out[mode] = {
                "n": len(rows),
                "median_s": statistics.median(durs) if durs else None,
                "mean_s": statistics.fmean(durs) if durs else None,
                "queue_accuracy_vs_gold": (sum(r["final_queue"] == r["gold_queue"] for r in gold) / len(gold))
                if gold else None,
                "suggestion_accept_rate": (sum(r["accepted"] for r in acc) / len(acc)) if acc else None,
            }
        m, a = out["manual"]["median_s"], out["assisted"]["median_s"]
        out["median_time_saved_pct"] = (100 * (m - a) / m) if m and a is not None else None
        return out
