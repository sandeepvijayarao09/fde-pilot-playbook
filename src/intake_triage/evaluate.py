"""Offline eval harness: run a triage engine over labelled items and score it.

Writes results/<tag>/predictions.jsonl (one line per item, cached so a rerun only calls the
model for missing items) and results/<tag>/metrics.json.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .data import Item
from .taxonomy import QUEUES
from .triage import Triager


def run(triager: Triager, items: list[Item], out_dir: Path, workers: int = 1) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_path = out_dir / "predictions.jsonl"
    done: dict[str, dict] = {}
    if pred_path.exists():
        for line in pred_path.read_text().splitlines():
            d = json.loads(line)
            if d.get("queue") is not None or "llm failed" not in d.get("reason", ""):
                done[d["id"]] = d
    todo = [it for it in items if it.id not in done]

    def one(it: Item) -> dict:
        r = triager.triage(it.text).to_dict()
        r.update(id=it.id, text=it.text, intent=it.intent, gold_queue=it.queue, gold_urgency=it.urgency)
        return r

    if todo:
        with pred_path.open("w") as f:
            for d in done.values():
                f.write(json.dumps(d) + "\n")
            if workers > 1:
                with ThreadPoolExecutor(workers) as ex:
                    for d in ex.map(one, todo):
                        done[d["id"]] = d
                        f.write(json.dumps(d) + "\n")
                        f.flush()
            else:
                for it in todo:
                    d = one(it)
                    done[d["id"]] = d
                    f.write(json.dumps(d) + "\n")
                    f.flush()
    want = {it.id for it in items}
    return [d for k, d in done.items() if k in want]


def _f1(tp: int, fp: int, fn: int) -> float:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return 2 * p * r / (p + r) if p + r else 0.0


def score(preds: list[dict], thresholds=(0.0, 0.5, 0.7, 0.8, 0.9)) -> dict:
    n = len(preds)
    correct = [p["queue"] == p["gold_queue"] for p in preds]
    per_q = {}
    for q in QUEUES:
        tp = sum(p["queue"] == q and p["gold_queue"] == q for p in preds)
        fp = sum(p["queue"] == q and p["gold_queue"] != q for p in preds)
        fn = sum(p["queue"] != q and p["gold_queue"] == q for p in preds)
        per_q[q] = {"support": tp + fn, "f1": round(_f1(tp, fp, fn), 4)}
    u_tp = sum(p["urgency"] == "urgent" and p["gold_urgency"] == "urgent" for p in preds)
    u_fp = sum(p["urgency"] == "urgent" and p["gold_urgency"] != "urgent" for p in preds)
    u_fn = sum(p["urgency"] != "urgent" and p["gold_urgency"] == "urgent" for p in preds)
    lat = sorted(p["latency_ms"] for p in preds)
    cov = []
    for t in thresholds:
        auto = [p for p in preds if p["queue"] is not None and p["confidence"] >= t]
        cov.append({"min_confidence": t, "auto_routed": round(len(auto) / n, 4) if n else 0,
                    "accuracy_on_auto": round(sum(p["queue"] == p["gold_queue"] for p in auto) / len(auto), 4)
                    if auto else None})
    return {
        "n": n,
        "queue_accuracy": round(sum(correct) / n, 4) if n else None,
        "queue_macro_f1": round(statistics.fmean(v["f1"] for v in per_q.values() if v["support"]), 4),
        "urgent_support": u_tp + u_fn,
        "urgent_recall": round(u_tp / (u_tp + u_fn), 4) if u_tp + u_fn else None,
        "urgent_precision": round(u_tp / (u_tp + u_fp), 4) if u_tp + u_fp else None,
        "no_answer_rate": round(sum(p["queue"] is None for p in preds) / n, 4) if n else None,
        "latency_ms_p50": round(lat[len(lat) // 2], 1) if lat else None,
        "latency_ms_p95": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 1) if lat else None,
        "total_cost_usd": round(sum(p.get("cost_usd", 0) for p in preds), 4),
        "cost_per_item_usd": round(sum(p.get("cost_usd", 0) for p in preds) / n, 5) if n else None,
        "per_queue": per_q,
        "coverage": cov,
        "top_confusions": [f"{g} -> {q}: {c}" for (g, q), c in Counter(
            (p["gold_queue"], p["queue"]) for p in preds if p["queue"] != p["gold_queue"]).most_common(8)],
    }


def failures(preds: list[dict], k: int = 30) -> list[dict]:
    """Wrong queue or missed urgent, most confident mistakes first (the ones automation would ship)."""
    bad = [p for p in preds if p["queue"] != p["gold_queue"]
           or (p["gold_urgency"] == "urgent" and p["urgency"] != "urgent")]
    bad.sort(key=lambda p: -p.get("confidence", 0))
    return [{k2: p.get(k2) for k2 in ("id", "text", "intent", "gold_queue", "queue", "gold_urgency", "urgency",
                                       "confidence", "summary", "reason")} for p in bad[:k]]


def failures_by_intent(preds: list[dict]) -> list[tuple[str, int, int]]:
    tot, wrong = Counter(), Counter()
    for p in preds:
        tot[p["intent"]] += 1
        wrong[p["intent"]] += p["queue"] != p["gold_queue"]
    return sorted(((i, wrong[i], tot[i]) for i in tot if wrong[i]), key=lambda x: -x[1])


def save(out_dir: Path, preds: list[dict], extra: dict | None = None) -> dict:
    m = score(preds)
    if extra:
        m.update(extra)
    m["failures"] = failures(preds)
    m["failures_by_intent"] = failures_by_intent(preds)[:15]
    (out_dir / "metrics.json").write_text(json.dumps(m, indent=2) + "\n")
    return m


def paired(a: list[dict], b: list[dict]) -> dict:
    """Paired comparison on shared items: discordant counts + exact two-sided McNemar p-value."""
    from math import comb

    bm = {p["id"]: p for p in b}
    shared = [(p, bm[p["id"]]) for p in a if p["id"] in bm]
    a_only = sum(x["queue"] == x["gold_queue"] and y["queue"] != y["gold_queue"] for x, y in shared)
    b_only = sum(x["queue"] != x["gold_queue"] and y["queue"] == y["gold_queue"] for x, y in shared)
    n = a_only + b_only
    k = min(a_only, b_only)
    p = min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    return {"shared": len(shared), "a_right_b_wrong": a_only, "b_right_a_wrong": b_only, "mcnemar_p": p}


def compare_table(rows: dict[str, dict]) -> str:
    hdr = "| engine | n | queue acc | macro-F1 | urgent recall | urgent precision | p50 latency | cost/item |\n|---|---:|---:|---:|---:|---:|---:|---:|"
    lines = [hdr]
    for name, m in rows.items():
        lines.append(f"| {name} | {m['n']} | {m['queue_accuracy']:.3f} | {m['queue_macro_f1']:.3f} | "
                     f"{m['urgent_recall']:.3f} | {m['urgent_precision']:.3f} | {m['latency_ms_p50']:.1f} ms | "
                     f"${m['cost_per_item_usd']:.5f} |")
    return "\n".join(lines)
