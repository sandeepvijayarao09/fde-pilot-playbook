# Pilot-to-Production Playbook: Customer Intake Triage

A kit for running a customer-embedded LLM pilot end to end, built around one workflow: **intake
triage**. Each incoming message gets a queue and an urgency flag, and a reviewer confirms or fixes the suggestion.
The repo contains the working prototype (FastAPI + React), an offline eval harness, the
before/after time-study tooling, and the playbook and checklists that make the engagement repeatable.

> **Status:** the software, the offline evaluation and the playbook are built and were run.
> **No customer engagement has happened yet.** No interviews have been held, no organisation has used the app, and
> no time-saved number exists. Those parts of the spec are marked TBD in [RESULTS.md](RESULTS.md).
> The numbers below come from an offline proxy, the public Banking77 dataset.

![review UI](docs/screenshot-review.png)

## Headline offline results (300 held-out items, details in [RESULTS.md](RESULTS.md))

| engine | queue accuracy | urgent recall | p50 latency | cost/item |
|---|---:|---:|---:|---:|
| keyword rules (day-one baseline) | 0.687 | 0.429 | <0.1 ms | $0 |
| TF-IDF + logreg, 20 labels per intent | 0.900 | 0.800 | 0.2 ms | $0 |
| TF-IDF + logreg, all 10,003 labels | **0.967** | 0.886 | 0.2 ms | $0 |
| Claude Haiku zero-shot, prompt v1 | 0.820 | **0.943** | 2.1 s | $0.00019 |
| Claude Haiku zero-shot, prompt v2 (+6 routing rules) | 0.890 | **0.943** | 2.3 s | $0.00021 |

- The routing rules (prompt v2) fixed 31 items and broke 10 on the same held-out items:
  +7.0 points, exact McNemar p = 0.0015. The rules were written from a different sample.
- With no labels, the LLM is the right day-one engine. It catches 94% of urgent items and ties a
  classifier trained on 1,540 labels (p = 0.77). A customer with a full labelled backlog should start
  with the cheap classifier instead.
- Where the model failed, and the feedback for the model provider: [docs/field-feedback.md](docs/field-feedback.md).

## What the repo demonstrates (spec checklist)
| item | where |
|---|---|
| Discovery notes and use-case selection rationale | [playbook/discovery-interview-guide.md](playbook/discovery-interview-guide.md), [playbook/use-case-scorecard.md](playbook/use-case-scorecard.md), [docs/discovery/](docs/discovery/) (customer notes: TBD) |
| Measured before/after results | offline: [RESULTS.md](RESULTS.md); with users: tooling built ([measurement protocol](playbook/measurement-protocol.md), `/api/time-study`), numbers TBD |
| Reusable playbook and checklist | [playbook/README.md](playbook/README.md), [playbook/deployment-checklist.md](playbook/deployment-checklist.md), [playbook/feedback-log-template.md](playbook/feedback-log-template.md) |
| Field feedback on model success and failure | [docs/field-feedback.md](docs/field-feedback.md) (from the offline eval) |
| Design | [docs/design.md](docs/design.md), ADRs in [docs/adr/](docs/adr/) |

## Quick start
```bash
uv venv -p 3.12 && uv pip install -e '.[dev]'
.venv/bin/python -m pytest -q          # 30 tests
.venv/bin/triage demo                  # offline eval on the committed sample + full API flow, no network

# the app
(cd web && npm install && npm run build)
.venv/bin/triage download              # Banking77 from the HF datasets-server API
.venv/bin/triage serve --engine tfidf --full-train      # http://127.0.0.1:8793
.venv/bin/triage serve --engine claude:haiku            # uses your local `claude` CLI login
# Claude API directly. First: ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
.venv/bin/triage serve --engine anthropic              # needs: uv pip install -e '.[anthropic]'
OPENAI_API_KEY=... .venv/bin/triage serve --engine openai:gpt-4o-mini   # needs: uv pip install -e '.[openai]'
```

The UI has four views:
- **Inbox:** urgent items first.
- **Review:** in *assisted* mode the reviewer sees the suggestion; in *manual* mode, the baseline arm, the API leaves it out.
- **Intake:** paste in new messages.
- **Study:** median seconds per item in each arm, plus accuracy and suggestion-accept rate.

Overrides with a note are logged as `model_failure` feedback.

## Offline evaluation
```bash
triage eval --engine keyword --n 300 --seed 1
triage eval --engine tfidf --n 300 --seed 1 --train-per-intent 20     # cold-start curve
triage eval --engine claude:haiku --prompt v2 --n 300 --seed 1 --workers 4 --exclude-from claude-haiku-v1-n300-s0
triage compare <tag> <tag> ...           # table
triage paired <tagA> <tagB>              # discordant counts + exact McNemar p
```
Each run writes `results/runs/<tag>/predictions.jsonl` and `metrics.json`. The metrics include
accuracy, macro-F1, urgent recall and precision, coverage at confidence thresholds, top confusions
and the most confident failures. Predictions are cached, so rescoring costs nothing.

## Layout
```
src/intake_triage/  taxonomy.py (queues, urgent rule)  triage.py (engines, prompts, validation)
                    store.py (SQLite)  api.py (FastAPI)  evaluate.py  data.py  cli.py
web/                React + Vite review UI (served by FastAPI from web/dist)
playbook/           playbook, interview guide, scorecard, measurement protocol, checklist, feedback log
docs/               design, ADRs, field feedback, discovery notes (TBD)
results/runs/       committed eval outputs behind every number in RESULTS.md
data/               committed 1,540/154 stratified samples (Banking77, CC-BY-4.0)
```

## To use this with a real customer
1. Run the discovery guide with 2-3 people who do the work, and write their queues into `taxonomy.py`.
2. Import 100-300 of their labelled past items and run every engine on them.
3. Run the time study per the protocol, then work through the deployment checklist.

Before real data goes in, add auth and PII redaction. Neither is built.

Data: Banking77 (Casanueva et al., 2020), CC-BY-4.0. Code: MIT.
