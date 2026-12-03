# ADR 0001 — Canonical records and layers

Status: accepted for the first sprint (2026-12-03)

## Context

v0.1 is one curated table and its exports. The target needs legal text, versions, claims about that text and review decisions, without extraction ever publishing a legal conclusion by itself.

## Decision

Four layers, each with one home:

| Layer | Home | Contents | Mutability |
|---|---|---|---|
| Raw | `RawStore` (files) | bytes exactly as retrieved, plus a manifest of retrieval events | immutable objects, append-only manifest |
| Normalized | `CanonicalStore` (SQLite) | provisions, provision versions, observations, snapshot coverage, dated facts | append-only |
| Candidate | same store | assertions whose latest review event is anything but `approved` | append-only |
| Approved | same store, read through the `approved_assertions` view | assertions whose latest review event is `approved` | append-only |

Records:

- **Source** — an entry in `data/sources.csv` (catalogue) and a `source_id` on every retrieval.
- **Raw artifact** — SHA-256 of the bytes. One artifact, many retrieval events.
- **Provision** — a citable unit identified by citation (`/us/cfr/t21/s803.10`).
- **Provision version** — one exact text of a provision, identified by content hash.
- **Observation** — "artifact A, standing for snapshot date D, contained version V of provision P at bytes [s, e)".
- **Dated fact** — a publication, effective, compliance, amendment or issue date, each with its own source.
- **Assertion** — subject, predicate, object, scope, source span, method; never edited.
- **Review event** — one status transition, with actor, role, reason and time.

The seed stays its own graph, built by `scripts/build.py` from `data/seed.psv`. It is linked to the canonical layer only through `data/canonical/legacy_id_map.csv`.

RDF, the property graph and any search index are projections rebuilt from the store. They are never edited directly.

## Consequences

- One system of record per kind of fact, so graph and index can always be regenerated.
- The seed's summaries cannot leak into the approved layer: there is no code path from the seed to the assertion tables.
- SQLite is single-writer. That is acceptable for a prototype; the schema avoids SQLite-only features apart from trigger syntax, so a PostgreSQL migration is a port, not a redesign.
