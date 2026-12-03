# ADR 0008 — Deterministic candidates and read-only projections

Status: accepted for the third session (2026-12-03)

## Context

Phase 3 needs real assertions to review and phase 4 needs ways to read the store. No qualified reviewer has been named, so nothing can be approved yet. The earlier plan put the API and graph export after approved content; the owner asked for the next phase, so the mechanics were built first and serve an empty approved set for the real corpus.

## Decision

- **The first candidate generator is a pattern match, not a model.** It proposes `HAS_OBLIGATION` and `HAS_EXCEPTION` for numbered paragraphs that use a fixed list of phrases, quotes the whole paragraph at exact offsets, and creates `candidate` assertions as `extractor:modal_v1`. It resolves no actor, deadline or condition. It abstains on absent sections, unreliable hierarchy and paragraphs without an ID.
- **Review happens through the existing workflow.** `review-packet` renders the queue with evidence; `decide` records a transition. Separation of duties already stops the generator's identity from reviewing its own output.
- **Committed candidate summaries hold IDs, offsets and counts, not text.**
- **Search, graph CSV and the API are projections.** Each is rebuilt from the canonical store, holds nothing the store does not, and keeps approved assertions apart from the rest. The API has no endpoint for unapproved assertions.
- **The API uses the standard library**, GET only, bound to localhost, with a disclaimer on every response. FastAPI stays deferred (ADR 0006) until there is a second consumer or authentication to implement.
- **A provision lookup without a date answers for today**, so the response carries the stale-data caveat instead of silently answering for the last snapshot date.
- **The canonical store can be rebuilt from the raw store** for everything a parser produces. Assertions and review events are human records and are not rebuildable; they need their own backup.

## Consequences

- Phase 3 is still open: its gate is reviewed obligations, and there are none.
- Precision and recall of the generator are unknown. The first reviewed decisions are the data to measure them.
- The Neo4j loader script is untested and labelled so.
- An unauthenticated API must not be exposed beyond the local machine.
