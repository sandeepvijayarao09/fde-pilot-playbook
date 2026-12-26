# ADR 0004: call the Claude API directly, next to the CLI backend

Status: accepted (2026-12-26)

## Context
The measured Claude results went through `claude -p`. That needs a CLI login, starts a process per
message, and returns free text that we have to hope is JSON. A deployed pilot needs an API call.

## Decision
Add engine `anthropic[:model]` (default `claude-haiku-5-5`). Same prompts, same parser, same scorer.

- **Structured output.** A JSON schema fixes the queue and urgency ids. The parser still checks the
  confidence range, which the schema does not express.
- **Prompt caching.** The system prompt is the same on every call, so it is marked as the cached
  prefix; the customer message comes after it. A prefix shorter than the model's minimum is
  silently not cached, so the eval records token usage: check `usage.cache_read` in `metrics.json`.
- **Errors.** The SDK retries 429, 5xx and network errors; we do not retry those again. What still
  fails goes to a human with the reason. A reply cut short is asked once more. A refusal is not.
- **Cost.** Computed from the token counts of every billed call, including cut-off and refused ones.
- **An eval where every item failed exits with an error**, so a bad key cannot look like a bad model.

## Consequences
- The CLI backend stays, so the committed results can still be reproduced.
- Tests run the real SDK against a fake HTTP transport. **The backend has not been run against the
  live API yet**, so its accuracy, latency, cost and cache hit rate are not reported.
- To measure it on the same 300 held-out items, then compare with the CLI run:

```bash
triage eval --engine anthropic --prompt v2 --n 300 --seed 1 --workers 4 --exclude-from claude-haiku-v1-n300-s0
triage paired claude-haiku-v2-n300-s1-heldout anthropic-v2-n300-s1-heldout
```
