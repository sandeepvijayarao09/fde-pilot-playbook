# Design: intake triage pilot kit

## Problem
A small team reads every incoming request, decides which queue it belongs to and whether it is
urgent. The pilot question is whether an LLM suggestion makes that faster without making it
worse, and how to show that with numbers the team trusts.

## Components
```
intake (POST /api/messages) -> Triager.triage(text) -> decisions table
                                         |
reviewer opens item (GET /api/messages/{id}?mode=manual|assisted)   <- server stamps open time
reviewer submits (POST /api/reviews)  -> reviews table (duration_s, accepted, final labels)
override note -> feedback table (model_failure)       GET /api/time-study -> before/after summary
```
- `taxonomy.py`: the queue list and urgent rule; the one file a real pilot rewrites first.
- `triage.py`: three engines behind one `Triager` interface (ADR 0001): keyword rules,
  TF-IDF + logistic regression over fine intents, and an LLM (Claude API, Claude CLI or OpenAI) with
  versioned prompts. LLM replies are parsed against the schema; off-schema replies are retried
  once, then routed to a human with the error as the reason.
- `store.py`: SQLite (messages, decisions, reviews, feedback). Reviews carry the study arm.
- `api.py`: FastAPI; serves the built React app from `web/dist` when present.
- `evaluate.py`: offline harness: cached predictions, accuracy, macro-F1, urgent recall and
  precision, coverage at confidence thresholds, confusions, most-confident failures, paired
  McNemar test between two runs.
- `web/`: React review UI: inbox (urgent first), review panel with/without suggestion,
  intake form, time-study table, feedback log.

## Key decisions
- ADR 0001: one interface for all engines, so the baseline and the LLM are compared on the same
  harness and the kill switch is "use the keyword engine".
- ADR 0002: Banking77 as the offline proxy with a documented 77 -> 8 queue mapping.
- ADR 0003: timing is stamped by the server (open -> submit), never sent by the client.

## Guardrails
- Urgent items are sorted to the top, never closed automatically.
- `--min-confidence` marks low-confidence suggestions as needs_human (yellow in the UI).
- Manual arm hides the suggestion entirely (the API omits it), so the baseline is clean.
- Every decision and review is stored, so any number in a report can be recomputed.

## Not built (needs a customer)
Auth/SSO on the UI, PII redaction before the model call, import from the customer's real
channel (email/helpdesk), and the time study itself. The deployment checklist lists them.
