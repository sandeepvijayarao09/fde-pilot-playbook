"""Triage engines: keyword rules, a supervised TF-IDF model, and an LLM (Claude API, Claude CLI or OpenAI).

Every engine returns the same TriageResult so the API, the eval harness and the UI never care
which one produced a decision. LLM output is parsed and validated; anything off-schema is retried
once and then routed to a human (needs_human=True) rather than guessed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Iterable, Protocol

from .taxonomy import QUEUES, URGENCY_LEVELS, queue_for, urgency_for


@dataclass
class TriageResult:
    queue: str | None
    urgency: str
    summary: str = ""
    confidence: float = 0.0
    needs_human: bool = False
    reason: str = ""
    engine: str = ""
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    raw: str = field(default="", repr=False)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("raw", None)
        return d


class Triager(Protocol):
    name: str

    def triage(self, text: str) -> TriageResult: ...


# ---------------------------------------------------------------- keyword rules (manual-desk proxy)
_RULES: list[tuple[str, str]] = [
    (r"\b(stole|lost|compromis|hack|fraud|don'?t recogni[sz]e|not recogni[sz]e|didn'?t make|did not make|unauthori[sz]ed|someone (else )?used)", "fraud_security"),
    (r"\b(atm|cash machine|withdraw)", "cash_atm"),
    (r"\b(top.?up|topping up|top up|add(ing)? money|cheque|check deposit)", "top_up"),
    (r"\b(exchange|currenc|rate|fee|charge[ds]?\b|commission)", "fx_fees"),
    (r"\b(transfer|beneficiar|recipient|send(ing)? money|receive money|iban|swift)", "transfers"),
    (r"\b(refund|payment|declined|pending|charged twice|reverted|merchant|purchase)", "card_payments"),
    (r"\b(verif|identity|passcode|password|personal details|address|close my account|terminate|delete my account|age|country)", "account_identity"),
    (r"\b(card|pin|contactless|apple pay|google pay|visa|mastercard)", "cards"),
]
_URGENT = re.compile(r"\b(stole|lost|compromis|hack|fraud|recogni[sz]e|unauthori[sz]ed|twice|swallow|wrong amount)", re.I)


class KeywordTriager:
    """Regex rules of the kind a support lead writes on day one. First match wins."""

    name = "keyword"

    def triage(self, text: str) -> TriageResult:
        t0 = time.perf_counter()
        low = text.lower()
        queue = next((q for pat, q in _RULES if re.search(pat, low)), None)
        urgency = "urgent" if _URGENT.search(low) else "normal"
        return TriageResult(queue=queue, urgency=urgency, confidence=1.0 if queue else 0.0,
                            needs_human=queue is None, reason="no rule matched" if queue is None else "",
                            engine=self.name, latency_ms=(time.perf_counter() - t0) * 1000)


# ---------------------------------------------------------------- supervised baseline
class TfidfTriager:
    """TF-IDF + logistic regression over the 77 fine intents of a labelled backlog.

    Predicting the fine intent and mapping it to queue + urgency beats training separate queue and
    urgency classifiers: urgent items are rare (~10%), and a stand-alone urgency model learned to
    say "normal" (urgent recall 0.444 vs 0.611 for the intent route on the 154-item committed
    sample, both trained on the 1,540-item sample).
    Queue confidence = summed probability of the intents in the chosen queue.
    """

    name = "tfidf-logreg"

    def __init__(self, min_confidence: float = 0.0):
        self.min_confidence = min_confidence
        self._m = None

    def fit(self, texts: list[str], intents: list[str]) -> "TfidfTriager":
        import inspect

        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline

        # sklearn >= 1.10 renamed C to alpha (= 1/C); use whichever this version has.
        reg = ({"alpha": 0.1} if "alpha" in inspect.signature(LogisticRegression).parameters else {"C": 10.0})
        self._m = make_pipeline(TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True),
                                LogisticRegression(max_iter=3000, **reg)).fit(texts, intents)
        return self

    def triage(self, text: str) -> TriageResult:
        assert self._m is not None, "call fit() first"
        t0 = time.perf_counter()
        p = self._m.predict_proba([text])[0]
        classes = [str(c) for c in self._m.classes_]
        by_q: dict[str, float] = {}
        for c, pr in zip(classes, p):
            by_q[queue_for(c)] = by_q.get(queue_for(c), 0.0) + float(pr)
        queue = max(by_q, key=lambda q: by_q[q])
        intent = classes[int(p.argmax())]
        if queue_for(intent) != queue:  # top intent outvoted: best intent inside the chosen queue
            intent = max((c for c in classes if queue_for(c) == queue), key=lambda c: p[classes.index(c)])
        conf = by_q[queue]
        low = conf < self.min_confidence
        return TriageResult(queue=queue, urgency=urgency_for(intent), confidence=conf, summary=intent,
                            needs_human=low, reason="low confidence" if low else "", engine=self.name,
                            latency_ms=(time.perf_counter() - t0) * 1000)


# ---------------------------------------------------------------- LLM
SYSTEM_PROMPT = """You triage incoming customer messages for the support team of a digital bank.
Route each message to exactly one queue and set its urgency. Reply with ONLY a JSON object:
{"queue": <one queue id>, "urgency": "urgent" | "normal", "confidence": <0..1>, "summary": <=15 words for the agent}

Queues:
%s

Urgency is "urgent" only when the customer's money or account is at risk until someone acts:
lost, stolen or compromised card or phone; a card payment, cash withdrawal or direct debit the
customer does not recognise; a transaction charged twice; an ATM that kept the card; an ATM that
paid out the wrong amount. Everything else is "normal".
If the message fits no queue, use the closest one and a low confidence.""" % "\n".join(
    f"- {k}: {v}" for k, v in QUEUES.items())

# v2 = v1 + the routing rules a support lead gives a new hire for the boundary cases. Written after
# reading v1's confusions (fees vs product queues, ATM card retention, wallets); scored on a
# disjoint held-out sample so the rules are not graded on the items they were written from.
ROUTING_RULES_V2 = """

Routing rules for boundary cases (these override the queue descriptions):
1. Any question about a fee, charge, commission or exchange rate goes to fx_fees, whatever product
   it is about (transfer fee, top-up fee, ATM withdrawal fee, an unexplained extra charge on the
   statement) - EXCEPT a wrong exchange rate on a specific card payment, which is card_payments,
   and a wrong exchange rate on a specific cash withdrawal, which is cash_atm.
2. An ATM that kept/swallowed the card is cards (the customer needs a replacement card), urgent.
3. Apple Pay / Google Pay setup or use, including topping up via a wallet, is cards.
4. Which cards or currencies are supported, and whether a currency can be held, is fx_fees.
5. Proving where money came from (source of funds) is account_identity.
6. General questions about where ATMs can be used are cash_atm."""

PROMPTS = {"v1": SYSTEM_PROMPT, "v2": SYSTEM_PROMPT + ROUTING_RULES_V2}


class BackendError(RuntimeError):
    """A model call that gave no usable reply.

    `retryable` says whether asking again can help; `cost_usd` keeps the spend of calls that were
    billed but unusable (cut off or refused), so cost per item is not understated.
    """

    def __init__(self, message: str, retryable: bool, cost_usd: float = 0.0):
        super().__init__(message)
        self.retryable, self.cost_usd = retryable, cost_usd


class LLMBackend(Protocol):
    name: str

    def complete(self, system: str, user: str) -> tuple[str, float]:
        """Return (text, cost_usd)."""


class ClaudeCLIBackend:
    """Uses the local `claude -p` CLI (the author's own login). No tools, no MCP, no session."""

    def __init__(self, model: str = "haiku", timeout_s: float = 90):
        self.model, self.timeout_s = model, timeout_s
        self.name = f"claude-{model}"

    def complete(self, system: str, user: str) -> tuple[str, float]:
        cmd = ["claude", "-p", user, "--model", self.model, "--system-prompt", system, "--tools", "",
               "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
               "--output-format", "json"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_s, check=True)
        d = json.loads(out.stdout)
        return str(d.get("result", "")), float(d.get("total_cost_usd") or 0.0)


# Structured output: the API constrains the reply to this shape, so queue and urgency are always
# known ids. The confidence range is not expressible here; parse_llm_json still checks it.
TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "queue": {"type": "string", "enum": list(QUEUES)},
        "urgency": {"type": "string", "enum": list(URGENCY_LEVELS)},
        "confidence": {"type": "number", "description": "0 to 1"},
        "summary": {"type": "string", "description": "at most 15 words, for the agent"},
    },
    "required": ["queue", "urgency", "confidence", "summary"],
    "additionalProperties": False,
}


class AnthropicBackend:
    """Claude through the Messages API. Needs `pip install .[anthropic]` and API credentials.

    - Structured output (TRIAGE_SCHEMA) instead of hoping for JSON in free text.
    - The system prompt is identical on every call, so it is the cached prefix; the customer
      message comes after it.
    - The SDK already retries 429, 5xx and network errors with backoff, so those are not retried
      again by LLMTriager.
    """

    # USD per 1M tokens for prompts up to 100K tokens (checked 2026-12); update before quoting costs.
    PRICES = {"claude-haiku-5-5": {"input": 0.10, "cache_write": 0.125, "cache_read": 0.01, "output": 0.50}}
    # The model thinks before answering and thinking counts toward this cap, so leave room.
    MAX_TOKENS = 2048

    def __init__(self, model: str = "claude-haiku-5-5", effort: str = "low", client=None):
        import anthropic  # optional dependency

        if model not in self.PRICES:
            raise ValueError(f"no price for {model!r}; add it to AnthropicBackend.PRICES")
        self._sdk, self.model, self.effort = anthropic, model, effort
        self.client = client or anthropic.Anthropic(timeout=30.0, max_retries=3)
        self.name = f"anthropic-{model}"
        self.usage = {"calls": 0, "input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
        self._lock = threading.Lock()  # the eval harness calls complete() from several threads

    def complete(self, system: str, user: str) -> tuple[str, float]:
        sdk = self._sdk
        try:
            r = self.client.messages.create(
                model=self.model, max_tokens=self.MAX_TOKENS,
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": TRIAGE_SCHEMA}})
        except (TypeError, sdk.CredentialsError) as e:
            # The SDK raises a plain TypeError when it finds no credentials at all.
            if isinstance(e, TypeError) and "authentication" not in str(e):
                raise
            raise BackendError("no API credentials found; set ANTHROPIC_API_KEY", retryable=False) from e
        except sdk.AuthenticationError as e:
            raise BackendError("API credentials were rejected (401)", retryable=False) from e
        except sdk.RateLimitError as e:
            raise BackendError("still rate limited after SDK retries (429)", retryable=False) from e
        except sdk.APIStatusError as e:
            raise BackendError(f"API error {e.status_code}: {e.message}", retryable=False) from e
        except sdk.APIConnectionError as e:  # includes timeouts
            raise BackendError(f"could not reach the API: {e}", retryable=False) from e

        cost = self._record(r.usage)
        if r.stop_reason == "refusal":
            raise BackendError("the model declined this message", retryable=False, cost_usd=cost)
        if r.stop_reason != "end_turn":  # e.g. max_tokens: the JSON may be cut short
            raise BackendError(f"incomplete reply (stop_reason={r.stop_reason})", retryable=True, cost_usd=cost)
        # Thinking blocks can come first, so pick the text block by type, not by position.
        return next((b.text for b in reversed(r.content) if b.type == "text"), ""), cost

    def _record(self, u) -> float:
        n = {"input": u.input_tokens, "cache_write": u.cache_creation_input_tokens or 0,
             "cache_read": u.cache_read_input_tokens or 0, "output": u.output_tokens}
        with self._lock:
            self.usage["calls"] += 1
            for k, v in n.items():
                self.usage[k] += v
        return sum(v * self.PRICES[self.model][k] for k, v in n.items()) / 1e6


class OpenAIBackend:
    """OpenAI Chat Completions. Needs OPENAI_API_KEY and `pip install .[openai]`."""

    # USD per 1M tokens (input, output); update from the provider's price page before quoting costs.
    PRICES = {"gpt-4o-mini": (0.15, 0.60)}

    def __init__(self, model: str = "gpt-4o-mini"):
        from openai import OpenAI  # optional dependency

        self.model, self.client = model, OpenAI()
        self.name = f"openai-{model}"

    def complete(self, system: str, user: str) -> tuple[str, float]:
        r = self.client.chat.completions.create(
            model=self.model, temperature=0, response_format={"type": "json_object"},
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        pin, pout = self.PRICES.get(self.model, (0.0, 0.0))
        u = r.usage
        cost = (u.prompt_tokens * pin + u.completion_tokens * pout) / 1e6 if u else 0.0
        return r.choices[0].message.content or "", cost


def parse_llm_json(text: str) -> dict:
    """Extract and validate the JSON object; raise ValueError if off-schema."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in reply")
    d = json.loads(m.group(0))
    if d.get("queue") not in QUEUES:
        raise ValueError(f"unknown queue {d.get('queue')!r}")
    if d.get("urgency") not in URGENCY_LEVELS:
        raise ValueError(f"bad urgency {d.get('urgency')!r}")
    c = float(d.get("confidence", 0.0))
    if not 0.0 <= c <= 1.0:
        raise ValueError("confidence out of range")
    d["confidence"] = c
    d["summary"] = str(d.get("summary", ""))[:200]
    return d


class LLMTriager:
    def __init__(self, backend: LLMBackend, min_confidence: float = 0.0, retries: int = 1, prompt: str = "v2"):
        self.backend, self.min_confidence, self.retries = backend, min_confidence, retries
        self.prompt_version, self.system = prompt, PROMPTS[prompt]
        self.name = f"{backend.name}-prompt{prompt}"

    def triage(self, text: str) -> TriageResult:
        t0 = time.perf_counter()
        cost, raw, err = 0.0, "", ""
        user = f"Customer message:\n<<<\n{text}\n>>>"
        for _ in range(self.retries + 1):
            try:
                raw, c = self.backend.complete(self.system, user)
                cost += c
                d = parse_llm_json(raw)
                low = d["confidence"] < self.min_confidence
                return TriageResult(queue=d["queue"], urgency=d["urgency"], summary=d["summary"],
                                    confidence=d["confidence"], needs_human=low,
                                    reason="low confidence" if low else "", engine=self.name,
                                    latency_ms=(time.perf_counter() - t0) * 1000, cost_usd=cost, raw=raw)
            except BackendError as e:
                cost += e.cost_usd
                err = str(e)[:300]
                if not e.retryable:
                    break
            except (ValueError, json.JSONDecodeError, subprocess.SubprocessError, OSError) as e:
                err = f"{type(e).__name__}: {e}"[:300]
        return TriageResult(queue=None, urgency="normal", needs_human=True, reason=f"llm failed: {err}",
                            engine=self.name, latency_ms=(time.perf_counter() - t0) * 1000,
                            cost_usd=cost, raw=raw)


def make_triager(engine: str, train_items: Iterable | None = None, min_confidence: float = 0.0,
                 prompt: str = "v2") -> Triager:
    if engine == "keyword":
        return KeywordTriager()
    if engine == "tfidf":
        items = list(train_items or [])
        if not items:
            raise ValueError("tfidf needs labelled training items")
        return TfidfTriager(min_confidence).fit([i.text for i in items], [i.intent for i in items])
    if engine.startswith("claude"):
        if not shutil.which("claude"):
            raise RuntimeError("claude CLI not on PATH")
        model = engine.split(":", 1)[1] if ":" in engine else "haiku"
        return LLMTriager(ClaudeCLIBackend(model), min_confidence, prompt=prompt)
    if engine.startswith("anthropic"):
        model = engine.split(":", 1)[1] if ":" in engine else "claude-haiku-5-5"
        return LLMTriager(AnthropicBackend(model), min_confidence, prompt=prompt)
    if engine.startswith("openai"):
        if not os.environ.get("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY not set")
        model = engine.split(":", 1)[1] if ":" in engine else "gpt-4o-mini"
        return LLMTriager(OpenAIBackend(model), min_confidence, prompt=prompt)
    raise ValueError(f"unknown engine {engine!r}")
