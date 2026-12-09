# Use-case selection scorecard

Score each candidate workflow 1-5 per row after discovery. Multiply value by the others' average
only if you want a single number; the rule that matters is: **pick the highest total whose risk
score is at least 3** (i.e. a wrong answer is cheap to catch and undo).

| criterion | 1 | 3 | 5 |
|---|---|---|---|
| Value | < 1 h/week saved across the team | 3-5 h/week | > 10 h/week, or a missed-urgent problem today |
| Feasibility | the model can't see what the human uses | most context is in the item text | everything needed is in the item text |
| Risk (higher = safer) | a wrong answer reaches a customer unreviewed | wrong answer costs a delay | a human reviews every output |
| Measurability | no repeat volume, no labels | ~30 items/week, labels by hand | 100+ items/week with historical labels |
| Owner | nobody owns it | owner with little time | owner who will meet weekly |

## Worked rationale: why this repo's reference workflow is intake triage

This is the reasoning used to choose the workflow this kit is built around, not a score from a
customer engagement (none has been run yet).

| candidate | value | feasibility | risk | measurability | owner | note |
|---|:-:|:-:|:-:|:-:|:-:|---|
| Intake triage (route + urgency) | 4 | 5 | 4 | 5 | ? | one decision per item, timed per item, human confirms each |
| Drafting first replies | 4 | 3 | 2 | 3 | ? | a bad draft can reach a customer; quality is hard to time |
| Summarising long threads | 2 | 4 | 4 | 2 | ? | value only for long items; no clean before/after |
| Answering FAQs automatically | 5 | 3 | 1 | 4 | ? | highest value but a wrong answer goes straight to the customer |

Triage scores highest with safe risk, and it produces the labelled data (reviewer decisions)
that later use cases (drafts, auto-answers) need. Owner is "?" until a real customer is found.
