# Deployment checklist

Tick every box before the triage suggestions are used on live items. Owner signs at the bottom.

## Ownership
- [ ] Named business owner (reads the weekly metric, decides on changes).
- [ ] Named technical owner (on call for the app; knows the kill switch).
- [ ] Escalation path written down for "the tool is wrong / down".

## Data and privacy
- [ ] Data-processing terms with the model provider reviewed (retention, training opt-out, region).
- [ ] PII rules agreed in writing: what may be sent to the model, what is redacted first.
- [ ] Database location, backups and retention period set (`triage.db` or the production DB).
- [ ] Access control on the review UI (it is unauthenticated in this repo: put it behind the
      organisation's SSO / VPN, or add auth, before real data goes in).

## Model behaviour
- [ ] Offline eval on >= 100 of the customer's own labelled items, report filed (`results/`).
- [ ] Urgent recall on that set meets the owner's bar (decide the bar *before* looking).
- [ ] Confidence threshold chosen from the coverage table (`metrics.json` -> `coverage`);
      below it the item is marked needs_human (`--min-confidence`).
- [ ] Off-schema / failed model replies route to a human, never guessed (built in: `LLMTriager`).
- [ ] Urgent items are never auto-closed; they are only moved to the top of the inbox.
- [ ] Prompt version pinned (`--prompt`), and any change re-runs the offline eval first.

## Operations
- [ ] Kill switch: run with `--engine keyword` (or stop the service) and the desk works as before.
- [ ] Latency and cost per item measured on live traffic for one day and within budget.
- [ ] Logging: every decision and review stored (decisions, reviews tables).
- [ ] Rate limits / provider outage behaviour tested (items fall back to needs_human).

## Measurement and feedback
- [ ] Time study done per measurement-protocol.md, numbers shared with the owner.
- [ ] Weekly review slot for the feedback log (feedback-log-template.md).
- [ ] Provider feedback channel identified (account team / support / forum).

## Rollout
- [ ] Week 1: assisted mode for one reviewer, all suggestions double-checked.
- [ ] Week 2: all reviewers, assisted mode; compare override rate with week 1.
- [ ] Go/no-go meeting with the owner before any automatic routing without review.

Signed (owner, date): ______________________
