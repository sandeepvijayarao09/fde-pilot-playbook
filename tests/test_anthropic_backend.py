"""The Claude API backend through the real SDK, with a fake HTTP transport (no network, no key)."""
import json

import anthropic
import httpx2
import pytest

from intake_triage import cli
from intake_triage.taxonomy import QUEUES
from intake_triage.triage import PROMPTS, AnthropicBackend, LLMTriager, make_triager

GOOD = {"queue": "cards", "urgency": "normal", "confidence": 0.9, "summary": "PIN change"}


def message(text=json.dumps(GOOD), stop="end_turn", **usage):
    content = [{"type": "thinking", "thinking": "", "signature": "s"}]
    if text:
        content.append({"type": "text", "text": text})
    u = {"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    return 200, {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                 "content": content, "stop_reason": stop, "stop_sequence": None, "usage": {**u, **usage}}


def error(status, kind):
    return status, {"type": "error", "error": {"type": kind, "message": "boom"}}


def backend(*replies, max_retries=0):
    """A backend that serves `replies` in order (the last one repeats) and records request bodies."""
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        status, body = replies[min(len(sent), len(replies)) - 1]
        return httpx2.Response(status, json=body, headers={"retry-after-ms": "1"})

    client = anthropic.Anthropic(
        api_key="test", base_url="https://api.test", max_retries=max_retries,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    return AnthropicBackend(client=client), sent


def test_request_uses_schema_and_caches_only_the_system_prompt():
    b, sent = backend(message())
    r = LLMTriager(b).triage("How do I change my PIN?")
    assert (r.queue, r.urgency, r.confidence, r.needs_human) == ("cards", "normal", 0.9, False)
    req = sent[0]
    assert req["system"] == [{"type": "text", "text": PROMPTS["v2"], "cache_control": {"type": "ephemeral"}}]
    assert "PIN" in req["messages"][0]["content"] and "cache_control" not in json.dumps(req["messages"])
    schema = req["output_config"]["format"]["schema"]
    assert schema["properties"]["queue"]["enum"] == list(QUEUES)
    assert "temperature" not in req  # Haiku 5.5 rejects non-default sampling


def test_cached_prefix_is_identical_across_messages():
    b, sent = backend(message())
    t = LLMTriager(b)
    t.triage("first")
    t.triage("second")
    assert sent[0]["system"] == sent[1]["system"] and sent[0]["output_config"] == sent[1]["output_config"]


def test_cost_prices_each_token_type():
    b, _ = backend(message(input_tokens=1_000_000, output_tokens=1_000_000,
                           cache_creation_input_tokens=1_000_000, cache_read_input_tokens=1_000_000))
    assert LLMTriager(b).triage("x").cost_usd == pytest.approx(0.10 + 0.50 + 0.125 + 0.01)
    assert b.usage == {"calls": 1, "input": 10**6, "cache_write": 10**6, "cache_read": 10**6, "output": 10**6}


def test_cut_off_reply_is_retried_and_both_calls_are_billed():
    b, sent = backend(message('{"queue": "ca', stop="max_tokens"), message())
    r = LLMTriager(b).triage("x")
    assert r.queue == "cards" and len(sent) == 2
    assert r.cost_usd == pytest.approx(2 * (100 * 0.10 + 50 * 0.50) / 1e6)


def test_refusal_goes_to_a_human_without_a_second_call():
    b, sent = backend(message(None, stop="refusal"))
    r = LLMTriager(b).triage("x")
    assert r.needs_human and r.queue is None and "declined" in r.reason
    assert len(sent) == 1 and r.cost_usd > 0


@pytest.mark.parametrize("status,kind,reason", [
    (401, "authentication_error", "credentials"),
    (400, "invalid_request_error", "API error 400"),
    (429, "rate_limit_error", "rate limited"),
    (529, "overloaded_error", "API error 529"),
])
def test_api_errors_go_to_a_human(status, kind, reason):
    b, sent = backend(error(status, kind))
    r = LLMTriager(b).triage("x")
    assert r.needs_human and r.queue is None and reason in r.reason
    assert len(sent) == 1


def test_network_failure_goes_to_a_human():
    def down(request):
        raise httpx2.ConnectError("no route")

    client = anthropic.Anthropic(api_key="test", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(down)))
    r = LLMTriager(AnthropicBackend(client=client)).triage("x")
    assert r.needs_human and "could not reach" in r.reason


def test_missing_credentials_are_reported(monkeypatch, tmp_path):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_CONFIG_DIR", raising=False)
    r = LLMTriager(AnthropicBackend()).triage("x")
    assert r.needs_human and "no API credentials" in r.reason


def test_engine_name_selects_the_api_not_the_cli(monkeypatch):
    monkeypatch.setattr("intake_triage.triage.shutil.which", lambda _: "/bin/claude")  # CI has no CLI
    assert make_triager("anthropic").backend.name == "anthropic-claude-haiku-5-5"
    assert make_triager("claude").backend.name == "claude-haiku"


def test_sdk_retries_a_rate_limit_then_succeeds():
    b, sent = backend(error(429, "rate_limit_error"), message(), max_retries=1)
    assert LLMTriager(b).triage("x").queue == "cards" and len(sent) == 2


def test_out_of_range_confidence_is_still_caught():
    b, sent = backend(message(json.dumps({**GOOD, "confidence": 7})))
    assert LLMTriager(b).triage("x").needs_human and len(sent) == 2


def test_unpriced_model_is_rejected():
    with pytest.raises(ValueError, match="no price"):
        AnthropicBackend("claude-unknown")


def run_eval(monkeypatch, tmp_path, b):
    monkeypatch.setattr(cli, "make_triager", lambda *a, **k: LLMTriager(b))
    monkeypatch.chdir(cli.Path(__file__).resolve().parents[1])
    return cli.main(["eval", "--engine", "anthropic", "--sample", "--tag", "t", "--results", str(tmp_path)])


def test_eval_saves_usage_and_keeps_it_when_rescoring(monkeypatch, tmp_path):
    run_eval(monkeypatch, tmp_path, backend(message(cache_read_input_tokens=600))[0])
    first = json.loads((tmp_path / "t/metrics.json").read_text())
    assert first["usage"]["calls"] == first["n"] == 154 and first["prompt"] == "v2"
    b, sent = backend(message())
    run_eval(monkeypatch, tmp_path, b)  # all predictions cached: no calls
    assert not sent and json.loads((tmp_path / "t/metrics.json").read_text())["usage"] == first["usage"]


def test_eval_fails_loudly_when_every_item_failed(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="credentials"):
        run_eval(monkeypatch, tmp_path, backend(error(401, "authentication_error"))[0])
