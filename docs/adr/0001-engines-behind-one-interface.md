# ADR 0001: one Triager interface for rules, a classifier and the LLM

Status: accepted (2026-12-09)

## Context
A pilot has to show the LLM beats what the team could do without it. If the baseline and the
LLM run through different code, the comparison is not trusted, and switching off the LLM in
production becomes a code change.

## Decision
Every engine implements `triage(text) -> TriageResult` with the same fields (queue, urgency,
confidence, needs_human, reason, latency, cost). The eval harness, the API and the UI only see
that type. Engines: `keyword`, `tfidf`, `claude[:model]`, `openai[:model]`,
`anthropic[:model]` (added in ADR 0004).

## Consequences
- The offline comparison table is apples to apples (same items, same scorer).
- Kill switch = restart with `--engine keyword`; the desk keeps working.
- The OpenAI backend is implemented but was not run here (no API key on this machine); its
  numbers are not reported.
