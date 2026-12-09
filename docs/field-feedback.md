# Field feedback: where the model succeeded and failed

Source: the offline evaluation on Banking77 (public data), **not** a customer deployment. Model:
Claude Haiku (`claude -p --model haiku`, the CLI reports `claude-haiku-5-5`), prompt v2, 300
held-out test items (`results/runs/claude-haiku-v2-n300-s1-heldout/`). Queue accuracy 0.890,
urgent recall 0.943 (33/35), 33 queue errors.

Categories below are my hand reading of the 30 most confident errors (`metrics.json` ->
`failures`), so the counts are a judgement, not an automatic metric.

## What worked
- **Urgent recall held at 0.943** with both prompts: lost/stolen/compromised cards and phones were
  pulled forward in every case seen; the 2 misses are below.
- **Schema failures were rare**: of 899 items triaged by the LLM across the three runs, 898 got a
  valid JSON reply with a known queue; 1 (prompt v1, held-out run) failed twice and was routed to
  needs_human, as designed, instead of being guessed.
- **Routing rules worked as instructions**: adding six boundary rules (prompt v2) fixed 31 items and
  broke 10 on the same 300 held-out items (exact McNemar p = 0.0015), +7.0 points accuracy.

## Where it failed (30 most confident errors)
| category | count | example (gold -> predicted) | fix owner |
|---|---:|---|---|
| A routing rule over-applied | 10 | "Do you guys accept Visa or Mastercard?" cards -> fx_fees; "Is it possible to deposit money in GBP?" transfers -> fx_fees | us: rule 4 conflicted with the queue map (visa_or_mastercard is in cards); fix the rule text |
| Top-up vs transfer boundary | 7 | "I don't understand how to top up my account" transfers -> top_up | taxonomy: the dataset label is arguable; ask the owner |
| Declined card: card problem or payment problem | 6 | "My virtual card was declined..." cards -> card_payments | taxonomy: merge or define by "card broken" vs "this payment" |
| Missed urgent | 2 | "Some of my card payments look different than where I purchased products from" fraud_security/urgent -> card_payments/normal | model: indirect wording of an unrecognised payment |
| Other | 5 | "how long til my cash out goes through?" cash_atm -> transfers | mixed |

## Feedback to the model provider (model weaknesses, not our taxonomy)
1. **Self-reported confidence is weakly informative.** 10 of the 33 queue errors (and 11 of the
   30 most confident errors) carried confidence >= 0.90. Auto-routing only items with confidence >= 0.9 keeps 56% of traffic at
   0.941 accuracy vs 0.890 overall, so it helps, but a 0.9 does not mean 90% right on the errors
   that matter. A calibrated score or logprobs through the CLI would make thresholds safer.
2. **Over-generalising a stated rule.** "Any question about a fee... goes to fx_fees" pulled in
   currency questions with no fee in them ("receive my salary in GBP"). The model treated topic
   similarity as rule match.
3. **Indirect fraud wording.** "Payments look different than where I purchased" was read as a
   merchant-name question, not an unrecognised payment. Urgent misses are the costliest error class.

## Not a model problem
- Several "errors" are label noise in the public dataset (e.g. a message about a declined *card
  purchase* labelled `declined_transfer`). In a real pilot the owner's labels replace these.
