# ADR 0002: Banking77 as the offline proxy, with a 77 -> 8 queue mapping

Status: accepted (2026-12-09)

## Context
The spec asks for a customer engagement. Before one exists, the prototype still needs realistic
messages with known answers to choose an engine and tune prompts. The CFPB complaint API was
tried first, but its public search results no longer include complaint narratives, so there was
no text to triage.

## Decision
Use Banking77 (13,083 customer messages to a digital bank, 77 intents, CC-BY-4.0), fetched from
the Hugging Face datasets-server API. Collapse intents into 8 queues a small support desk would
actually run, and mark 9 intents as urgent (money or account at risk now). Commit a small
stratified sample (1,540 train / 154 test) for tests and CI; full data is downloaded on demand.

## Consequences
- The mapping is a design choice; some LLM "errors" are disagreements with it (documented in
  docs/field-feedback.md). In a real pilot the customer's queue list replaces it.
- Banking77 has label noise; numbers here are about the method, not about any customer.
- Prompt changes are scored only on items the change was not written from (`--exclude-from`).
