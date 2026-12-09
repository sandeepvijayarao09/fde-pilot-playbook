"""Proxy dataset loader (Banking77 via the Hugging Face datasets-server API, no extra deps)."""
from __future__ import annotations

import json
import random
import time
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .taxonomy import queue_for, urgency_for

API = "https://datasets-server.huggingface.co/rows?dataset=PolyAI%2Fbanking77&config=default&split={split}&offset={off}&length=100"
RAW_DIR = Path("data/raw")


@dataclass(frozen=True)
class Item:
    id: str
    text: str
    intent: str

    @property
    def queue(self) -> str:
        return queue_for(self.intent)

    @property
    def urgency(self) -> str:
        return urgency_for(self.intent)


def _get(url: str, tries: int = 7) -> dict:
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r)
        except Exception:  # network hiccup / HTTP 429 rate limit
            if i == tries - 1:
                raise
            time.sleep(10 * (i + 1))
    raise RuntimeError("unreachable")


def download(split: str, out_dir: Path = RAW_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"banking77_{split}.jsonl"
    if out.exists():
        return out
    first = _get(API.format(split=split, off=0))
    names = first["features"][1]["type"]["names"]
    total = first["num_rows_total"]
    rows = list(first["rows"])
    for off in range(100, total, 100):
        time.sleep(0.5)  # be polite to the free datasets-server API
        rows.extend(_get(API.format(split=split, off=off))["rows"])
    tmp = out.with_suffix(".tmp")
    with tmp.open("w") as f:
        for r in rows:
            f.write(json.dumps({"id": f"{split}-{r['row_idx']}", "text": r["row"]["text"],
                                "intent": names[r["row"]["label"]]}) + "\n")
    tmp.rename(out)
    return out


def load(path: Path) -> list[Item]:
    return [Item(**json.loads(line)) for line in Path(path).read_text().splitlines() if line.strip()]


def per_intent_sample(items: list[Item], k: int, seed: int = 0) -> list[Item]:
    """k labelled examples per intent: what a customer can label in an afternoon at small k."""
    rng = random.Random(seed)
    groups: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        groups[it.intent].append(it)
    out: list[Item] = []
    for g in sorted(groups):
        members = sorted(groups[g], key=lambda x: x.id)
        out.extend(rng.sample(members, min(k, len(members))))
    return out


def stratified_sample(items: list[Item], n: int, seed: int = 0, key: str = "queue") -> list[Item]:
    """Sample n items with the same queue proportions as `items` (deterministic for a seed)."""
    rng = random.Random(seed)
    groups: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        groups[getattr(it, key)].append(it)
    out: list[Item] = []
    total = len(items)
    for g in sorted(groups):
        members = sorted(groups[g], key=lambda x: x.id)
        k = max(1, round(n * len(members) / total))
        out.extend(rng.sample(members, min(k, len(members))))
    rng.shuffle(out)
    return out[:n]
