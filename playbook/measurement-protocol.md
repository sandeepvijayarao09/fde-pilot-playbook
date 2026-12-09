# Measurement protocol: time saved against the manual baseline

The claim we want to be able to make: "with suggestions, reviewers triage an item in X s instead
of Y s, with the same or better accuracy". Anything not measured this way is not quoted.

## Setup
- Same reviewers in both arms (each reviewer is their own control).
- Items come from the live inbox or a held-back batch of real items the owner has labelled
  (`gold_queue` set at import), so accuracy can be checked.
- The app records time server-side: the clock starts when `GET /api/messages/{id}` opens an item
  and stops when `POST /api/reviews` arrives (`reviews.duration_s`). Reviewers cannot edit it.

## Procedure
1. Warm-up: each reviewer does 5 items in each arm (not counted) to learn the UI.
2. Alternate arms in blocks of 10 items: manual (no suggestion shown) then assisted, then manual...
   Alternating cancels out fatigue and time-of-day effects.
3. At least 30 counted items per arm per reviewer; 2-3 reviewers.
4. Reviewers note why when they override a suggestion (becomes a `model_failure` feedback row).

## Report (from `triage time-study --db <db>` or the UI "study" tab)
| metric | manual | assisted |
|---|---|---|
| reviews (n) | | |
| median seconds per item | | |
| accuracy vs owner labels | | |
| suggestion accepted | n/a | |

- Time saved = (median manual - median assisted) / median manual. Report per reviewer too.
- Report accuracy next to time: faster but less accurate is not a win.
- Exclude nothing silently. If an item is dropped (e.g. reviewer interrupted), list it.
- With n=30 per arm, quote the saving with its range across reviewers, not as a single exact figure.

## Status in this repo
No real reviewers have used it yet: the time-study numbers are **TBD**. The demo
(`triage demo`) drives the same endpoints with a scripted client to test the plumbing; its
timings are meaningless and are never reported.
