# Results

Everything here was measured on this machine (Apple M5 Pro) on 2026-12-09 from the runs in
`results/runs/` (each has `predictions.jsonl` and `metrics.json`). Data: Banking77 (PolyAI,
CC-BY-4.0), 77 intents collapsed into 8 queues + urgent flag (`taxonomy.py`). LLM: Claude Haiku
through the local `claude -p` CLI (the CLI reports model `claude-haiku-5-5`); latency includes
CLI start-up. Cost is what the CLI reports (`total_cost_usd`).

**What is not measured: anything with real users.** No discovery interviews have been run, no
organisation has used the app, and no time-saved number exists. Those rows are TBD below.

## Spec bullets -> evidence

| spec bullet / README item | status | evidence |
|---|---|---|
| Embedded with `<n>` users at `<org>` | **TBD** - no customer engagement yet | interview guide + notes template ready: playbook/discovery-interview-guide.md, docs/discovery/ |
| Cutting task time `<x>%` against the manual baseline | **TBD** - needs real reviewers | timing built (server-side, manual vs assisted arms): `/api/time-study`, playbook/measurement-protocol.md |
| Discovery notes and use-case selection rationale | rationale written; customer notes TBD | playbook/use-case-scorecard.md |
| Measured before/after results | offline only: keyword rules vs TF-IDF vs LLM, prompt v1 vs v2 (below) | results/runs/ |
| Reusable playbook and checklist | done | playbook/README.md, playbook/deployment-checklist.md |
| Field feedback on where the model succeeded and failed | done on the offline eval, not from users | docs/field-feedback.md |

## 1. Engines on 300 held-out test items (seed 1, disjoint from the seed-0 set used to write prompt v2)

| engine | queue acc | macro-F1 | urgent recall | urgent precision | p50 latency | p95 latency | cost/item |
|---|---:|---:|---:|---:|---:|---:|---:|
| keyword rules (day-one regexes) | 0.687 | 0.705 | 0.429 | 0.938 | <0.1 ms | | $0 |
| TF-IDF + logreg, 5 labels/intent (385) | 0.657 | 0.624 | 0.314 | 0.688 | 0.2 ms | | $0 |
| TF-IDF + logreg, 10 labels/intent (770) | 0.840 | 0.839 | 0.571 | 0.870 | 0.2 ms | | $0 |
| TF-IDF + logreg, 20 labels/intent (1,540) | 0.900 | 0.891 | 0.800 | 1.000 | 0.2 ms | | $0 |
| TF-IDF + logreg, all 10,003 train labels | **0.967** | **0.964** | 0.886 | 1.000 | 0.2 ms | | $0 |
| Claude Haiku zero-shot, prompt v1 | 0.820 | 0.812 | **0.943** | 0.971 | 2,098 ms | 3,364 ms | $0.00019 |
| Claude Haiku zero-shot, prompt v2 (+6 routing rules) | 0.890 | 0.890 | **0.943** | 0.971 | 2,298 ms | 3,439 ms | $0.00021 |

Urgent support on this set: 35 items. Total LLM spend for the three 300-item runs: $0.18.

Paired tests on the same 300 items (`triage paired A B`, exact McNemar):
- prompt v1 -> v2: v2 fixed 31 items, broke 10 -> +7.0 points, p = 0.0015.
- prompt v2 vs TF-IDF at 20 labels/intent: 21 vs 24 discordant, p = 0.77 (no detectable difference).

Coverage (prompt v2): routing automatically only when the model's confidence >= 0.9 covers 56.3%
of items at 0.941 accuracy; >= 0.7 covers 84.7% at 0.917; everything: 100% at 0.890.

## 2. Full test set (3,080 items), no LLM

| engine | queue acc | macro-F1 | urgent recall | urgent precision |
|---|---:|---:|---:|---:|
| keyword rules | 0.708 | 0.730 | 0.367 | 0.863 |
| TF-IDF + logreg (10,003 labels) | 0.963 | 0.957 | 0.931 | 0.974 |

(Keyword rules leave 12.0% of items unrouted; those count as wrong.)

## 3. Cold-start curve on the seed-0 set (299 items), and prompt v1 on it

| labels per intent | 1 | 2 | 5 | 10 | 20 | 50 | all (~130) | Haiku v1, 0 labels |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| queue accuracy | 0.331 | 0.425 | 0.666 | 0.759 | 0.873 | 0.903 | 0.950 | 0.813 |

Prompt v2's rules were written after reading prompt v1's confusions on this seed-0 set, which is
why v2 is only scored on the disjoint seed-1 set in section 1.

## 4. Design checks
- TF-IDF urgency: a separate urgent/normal classifier reached urgent recall 0.444 on the
  154-item committed sample vs 0.611 when urgency is derived from the predicted intent (same
  1,540 training items), so the intent route is used.
- LLM reply validation: 898 of 899 LLM-triaged items got valid JSON with a known queue; 1 failed
  twice and went to needs_human.

## Reading the numbers (what a pilot would take from this)
- If the customer has a labelled backlog (>= ~20 examples per category), a TF-IDF model is as
  good or better, 10,000x faster and free; start there and use the LLM for new categories.
- With no labels, the LLM gives 0.82-0.89 accuracy and 0.94 urgent recall on day one, and every
  reviewed item becomes a label.
- Routing rules from the owner were the largest single gain (+7 points); one of the six rules
  conflicted with the queue map and caused new errors (docs/field-feedback.md).

## Reproduce
```bash
uv venv -p 3.12 && uv pip install -e '.[dev]'
triage download
triage eval --engine keyword --n 0 --tag keyword-full
triage eval --engine tfidf   --n 0 --tag tfidf-full
triage eval --engine claude:haiku --prompt v1 --n 300 --seed 0 --workers 6
triage eval --engine claude:haiku --prompt v2 --n 300 --seed 1 --workers 4 --exclude-from claude-haiku-v1-n300-s0
triage paired claude-haiku-v1-n300-s1-heldout claude-haiku-v2-n300-s1-heldout
```
