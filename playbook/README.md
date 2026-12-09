# Pilot-to-production playbook: LLM intake triage

A repeatable way to take one LLM workflow from "a customer has a messy inbox" to "it runs in
production and we can show what it saved". Written for a small team (2-10 people) that triages
incoming requests by hand: a support desk, a clinic front office, a legal-aid intake line, a
volunteer group's shared inbox.

Status of this playbook: the software, the measurement tooling and the offline evaluation are
built and were run. **No customer engagement has been run with it yet**: phases 1, 4 and 6 below
are protocols, not reports. The "what we learned" notes come only from the offline evaluation on
the public Banking77 dataset (see ../RESULTS.md).

| phase | goal | output | time box |
|---|---|---|---|
| 0. Qualify | Is there one workflow worth automating? | go / no-go note | 1 call |
| 1. Discovery | Understand the workflow as it is done today | [interview notes](discovery-interview-guide.md), workflow map, queue list | week 1 |
| 2. Pick the use case | Choose the first workflow on value x feasibility x risk | [scorecard](use-case-scorecard.md) | 1 day |
| 3. Prototype | Hero workflow working on the customer's own data | running app (this repo), offline eval | 1 weekend |
| 4. Measure | Before/after with the real users | [time study](measurement-protocol.md) | week 2-3 |
| 5. Deploy | Production with guardrails and an owner | [deployment checklist](deployment-checklist.md) | week 3-4 |
| 6. Feedback loop | Failures become fixes, prompts and provider feedback | [feedback log](feedback-log-template.md) | ongoing |

## 0. Qualify (one call)
Go only if all four are true:
- one named person owns the workflow and will spend 2 hours a week with us for a month;
- the work repeats (at least ~30 items a week), so a time study can finish in two weeks;
- a wrong answer is recoverable (a human still reviews, or the cost of a misroute is a delay);
- we can get a sample of real past items (even 100, redacted).

## 1. Discovery
- Interview 2-3 people who do the work, not only their manager. Use the guide; watch them do 5
  real items live (screen share) and time them. That stopwatch number is the first baseline.
- Write down the queue list *in their words*, and every rule they apply that is not written
  anywhere ("fee questions go to Sam, whatever the product").
- Collect 100-300 past items with the queue they actually went to. This is the offline test set.

## 2. Pick the first use case
Score candidates 1-5 on value (hours a week x people), feasibility (does the data exist, can the
model see what the human sees), risk (cost of a wrong answer), and measurability (can we time it
in two weeks). Pick the highest total with risk >= 3. Triage/routing almost always wins over
drafting replies as the *first* use case: it is measurable per item, a human stays in the loop,
and a misroute costs minutes, not trust.

## 3. Prototype (one weekend)
1. Write the customer's queues into `taxonomy.py` (descriptions in their words) and their urgent
   rule into `URGENT_INTENTS` / the prompt.
2. Run the offline eval on their labelled sample with every engine:
   `triage eval --engine keyword`, `--engine tfidf`, `--engine claude:haiku`.
3. Read the confusions (`metrics.json` -> `top_confusions`, `failures`). Most early "model errors"
   are boundary cases the customer never wrote down; turn each into a routing rule *after asking
   the owner*, then re-score on items the rules were not written from (`--exclude-from`).
4. `triage serve` and click through 20 items with the owner.

What the offline run taught (Banking77 proxy, numbers in ../RESULTS.md):
- **Check whether they already have labels.** A TF-IDF classifier on all 10,003 labelled examples
  beat zero-shot Haiku (0.967 vs 0.890 queue accuracy on the same 300 held-out items) at
  ~10,000x lower latency. The LLM is the right first engine when labels are scarce: with routing
  rules it matched TF-IDF trained on 20 labelled examples per intent (1,540 labels; 0.890 vs 0.900,
  McNemar p = 0.77) and beat it at 5 per intent (0.657). The labels reviewers produce during the
  pilot can later train the cheap model.
- **Most LLM errors were taxonomy ambiguity**, not misreading: "can I top up with Apple Pay?" is a
  defensible top_up even though the mapping says cards. Write routing rules with the owner.
- **Measure urgent recall separately.** Overall accuracy hides whether the stolen-card messages
  get pulled forward; that is the number the owner cares about.

## 4. Measure with the users
Follow [measurement-protocol.md](measurement-protocol.md): same reviewers, alternating manual and
assisted arms, timer started by the server when an item opens and stopped on submit, at least 30
items per arm. Report median seconds per item for each arm, the difference, accuracy against the
owner's labels, and the suggestion-accept rate. Never quote a time saving the study did not measure.

## 5. Deploy
Work through [deployment-checklist.md](deployment-checklist.md). The non-negotiables: a named
owner, a confidence threshold below which items go to a human, urgent items never auto-closed,
PII handling agreed in writing, a kill switch, and a weekly metric the owner reads.

## 6. Feedback loop
Every override with a note becomes a `model_failure` row (the UI does this). Once a week: group
the failures, decide per group whether it is a routing rule, a taxonomy change, a data gap or a
model weakness, and send the model weaknesses to the provider with examples
([../docs/field-feedback.md](../docs/field-feedback.md) is the format).
