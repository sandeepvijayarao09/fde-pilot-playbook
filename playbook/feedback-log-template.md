# Feedback log

One row per user feedback item or model failure. The review UI writes `model_failure` rows when a
reviewer overrides a suggestion and adds a note; `GET /api/feedback` exports them. Triage weekly.

| date | item | kind | what happened | category | action | owner | status |
|---|---|---|---|---|---|---|---|
| | #id | model_failure / user_feedback / workflow_gap | quote the reviewer's note | routing rule / taxonomy / data gap / model weakness / UI | e.g. add rule 7 to prompt v3 | | open |

## Categories and what to do
- **Routing rule**: the right answer depends on a rule the team never wrote down. Confirm with the
  owner, add it to the prompt, re-run the offline eval on held-out items.
- **Taxonomy**: two queues overlap or one is missing. Change the queue list with the owner;
  relabel the affected eval items.
- **Data gap**: the message alone doesn't say enough (needs account history). Show the reviewer
  the missing context, or accept the item will stay manual.
- **Model weakness**: the instruction was clear and the model still got it wrong. Collect
  examples and send them to the provider in the format of ../docs/field-feedback.md.
- **UI**: the tool slowed the reviewer down. Fix before the next time-study block.
