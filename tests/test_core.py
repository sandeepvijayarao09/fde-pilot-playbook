import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from intake_triage import data, evaluate
from intake_triage.api import create_app
from intake_triage.store import Store
from intake_triage.taxonomy import INTENT_TO_QUEUE, QUEUES, URGENT_INTENTS
from intake_triage.triage import (KeywordTriager, LLMTriager, make_triager, parse_llm_json)

ROOT = Path(__file__).resolve().parents[1]
TRAIN = data.load(ROOT / "data/sample_train.jsonl")
TEST = data.load(ROOT / "data/sample_test.jsonl")


def test_taxonomy_covers_all_77_intents():
    intents = {i.intent for i in TRAIN} | {i.intent for i in TEST}
    assert len(intents) == 77
    assert intents == set(INTENT_TO_QUEUE)
    assert set(INTENT_TO_QUEUE.values()) == set(QUEUES)
    assert URGENT_INTENTS <= set(INTENT_TO_QUEUE)


def test_stratified_sample_is_deterministic_and_proportional():
    a = data.stratified_sample(TRAIN, 100, seed=1)
    b = data.stratified_sample(TRAIN, 100, seed=1)
    assert [x.id for x in a] == [x.id for x in b]
    assert len({x.queue for x in a}) == len(QUEUES)


def test_parse_llm_json_validates():
    d = parse_llm_json('sure: {"queue":"cards","urgency":"normal","confidence":0.9,"summary":"x"}')
    assert d["queue"] == "cards"
    for bad in ['{"queue":"nope","urgency":"normal","confidence":1}',
                '{"queue":"cards","urgency":"high","confidence":1}',
                '{"queue":"cards","urgency":"normal","confidence":3}', "no json"]:
        with pytest.raises(Exception):
            parse_llm_json(bad)


class FakeBackend:
    name = "fake"

    def __init__(self, replies):
        self.replies, self.calls = list(replies), 0

    def complete(self, system, user):
        self.calls += 1
        assert "Customer message" in user and "fraud_security" in system
        return self.replies.pop(0), 0.001


def test_llm_triager_retries_then_routes_to_human():
    t = LLMTriager(FakeBackend(["garbage", '{"queue":"top_up","urgency":"normal","confidence":0.8}']))
    r = t.triage("my top up failed")
    assert r.queue == "top_up" and not r.needs_human and r.cost_usd == pytest.approx(0.002)
    t2 = LLMTriager(FakeBackend(["bad", "still bad"]))
    r2 = t2.triage("x")
    assert r2.queue is None and r2.needs_human and "llm failed" in r2.reason


def test_llm_low_confidence_needs_human():
    t = LLMTriager(FakeBackend(['{"queue":"cards","urgency":"normal","confidence":0.4}']), min_confidence=0.6)
    assert t.triage("hm").needs_human


def test_keyword_rules_basic():
    k = KeywordTriager()
    assert k.triage("My card was stolen yesterday").queue == "fraud_security"
    assert k.triage("My card was stolen yesterday").urgency == "urgent"
    assert k.triage("hello there").needs_human


def test_tfidf_beats_keyword_on_sample(tmp_path):
    rows = {}
    for eng in ("keyword", "tfidf"):
        preds = evaluate.run(make_triager(eng, TRAIN), TEST, tmp_path / eng)
        rows[eng] = evaluate.score(preds)
    assert rows["tfidf"]["queue_accuracy"] > rows["keyword"]["queue_accuracy"]
    assert 0 <= rows["tfidf"]["urgent_recall"] <= 1


def test_eval_cache_skips_done_items(tmp_path):
    calls = {"n": 0}

    class Counting(KeywordTriager):
        def triage(self, text):
            calls["n"] += 1
            return super().triage(text)

    evaluate.run(Counting(), TEST[:10], tmp_path)
    evaluate.run(Counting(), TEST[:12], tmp_path)
    assert calls["n"] == 12
    m = evaluate.save(tmp_path, evaluate.run(Counting(), TEST[:12], tmp_path))
    assert m["n"] == 12 and "failures" in json.loads((tmp_path / "metrics.json").read_text())


def test_api_flow_and_time_study(tmp_path):
    store = Store(tmp_path / "t.db")
    c = TestClient(create_app(store, KeywordTriager()))
    a = c.post("/api/messages", json={"text": "How do I change my PIN?"}).json()
    b = c.post("/api/messages", json={"text": "Someone stole my card, help"}).json()
    inbox = c.get("/api/inbox").json()["items"]
    assert inbox[0]["id"] == b["message_id"]  # urgent first
    man = c.get(f"/api/messages/{a['message_id']}", params={"mode": "manual"}).json()
    assert "suggestion" not in man
    ast = c.get(f"/api/messages/{b['message_id']}", params={"mode": "assisted"}).json()
    assert ast["suggestion"]["queue"] == "fraud_security"
    time.sleep(0.01)
    r1 = c.post("/api/reviews", json={"message_id": a["message_id"], "reviewer": "r", "mode": "manual",
                                       "final_queue": "cards", "final_urgency": "normal",
                                       "open_token": man["open_token"]})
    r2 = c.post("/api/reviews", json={"message_id": b["message_id"], "reviewer": "r", "mode": "assisted",
                                       "final_queue": "fraud_security", "final_urgency": "urgent",
                                       "open_token": ast["open_token"],
                                       "decision_id": ast["suggestion"]["decision_id"]})
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["duration_s"] > 0
    ts = c.get("/api/time-study").json()
    assert ts["manual"]["n"] == 1 and ts["assisted"]["n"] == 1
    assert ts["assisted"]["suggestion_accept_rate"] == 1.0
    assert c.get("/api/inbox").json()["items"] == []
    bad = c.post("/api/reviews", json={"message_id": a["message_id"], "reviewer": "r", "mode": "manual",
                                        "final_queue": "nope", "final_urgency": "normal", "open_token": time.time()})
    assert bad.status_code == 422
    stale = c.post("/api/reviews", json={"message_id": a["message_id"], "reviewer": "r", "mode": "manual",
                                          "final_queue": "cards", "final_urgency": "normal", "open_token": 1.0})
    assert stale.status_code == 422
    assert c.post("/api/feedback", json={"kind": "model_failure", "note": "x"}).status_code == 200
    assert len(c.get("/api/feedback").json()["items"]) == 1


def test_time_study_empty_is_none(tmp_path):
    ts = Store(tmp_path / "e.db").time_study()
    assert ts["manual"]["n"] == 0 and ts["median_time_saved_pct"] is None


def test_paired_mcnemar():
    def p(i, ok):
        return {"id": str(i), "queue": "cards" if ok else "top_up", "gold_queue": "cards"}
    a = [p(i, i < 5) for i in range(20)]
    b = [p(i, True) for i in range(20)]
    r = evaluate.paired(a, b)
    assert r["shared"] == 20 and r["a_right_b_wrong"] == 0 and r["b_right_a_wrong"] == 15
    assert r["mcnemar_p"] < 0.001
    assert evaluate.paired(a, a)["mcnemar_p"] == 1.0


def test_prompt_versions():
    from intake_triage.triage import PROMPTS
    assert "Routing rules" in PROMPTS["v2"] and "Routing rules" not in PROMPTS["v1"]
    fb = FakeBackend(['{"queue":"cards","urgency":"normal","confidence":0.9}'])
    t = LLMTriager(fb, prompt="v1")
    assert t.name.endswith("promptv1") and t.triage("x").queue == "cards"


def test_demo_runs(tmp_path, monkeypatch):
    from intake_triage import cli
    monkeypatch.chdir(ROOT)
    assert cli.main(["demo", "--out", str(tmp_path / "demo")]) == 0
