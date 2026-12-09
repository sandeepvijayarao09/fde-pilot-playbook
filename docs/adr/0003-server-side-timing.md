# ADR 0003: time-study timing is stamped by the server

Status: accepted (2026-12-09)

## Context
"Cut task time by X%" is the headline number of a pilot. If the browser measured and sent the
duration, it could be wrong (tab left open, clock skew) or edited, and the customer would have
no reason to trust it.

## Decision
`GET /api/messages/{id}` returns an `open_token` = server time when the item was opened.
`POST /api/reviews` must echo it; the server computes `duration_s = now - open_token` and rejects
tokens older than 8 hours or in the future. The manual arm omits the suggestion from the
response entirely, so a manual reviewer cannot see it even in dev tools.

## Consequences
- Durations include reading time and any interruption; the protocol (alternating blocks, median
  not mean) handles outliers instead of the code silently trimming them.
- The token is not signed. That is fine for a pilot with known reviewers; production use behind
  SSO should sign it (HMAC) if the numbers feed anything contractual.
