# ADR 0004 — Qualified assertions and review

Status: accepted for the first sprint (2026-12-03)

## Decision

**Shape.** A claim is an assertion record (in RDF, an n-ary `regkg:Assertion` node), never a bare triple. It carries subject, predicate, object, scope, jurisdiction, the provision version it is grounded in, character offsets and the exact quote, the legal status of the source, validity dates (null = unknown), method, optional calibrated confidence, creator and time. RDF 1.2 triple terms were not used: the specification was still a Candidate Recommendation and rdflib 7.6 could not parse them when this was checked.

**Immutability.** An assertion is never edited. A correction is a new assertion with `supersedes` set.

**Status** is the latest entry of an append-only event log:

```
staged → extracted → candidate → reviewed → approved | rejected
candidate | reviewed | approved → disputed      (reason required; the unpublish path)
disputed → candidate | rejected
approved → superseded                            (reason required; successor must be approved)
```

**Rules.**

1. A quote must equal the stored provision text at the given offsets, or the assertion is not created.
2. Binding predicates (`HAS_OBLIGATION`, `HAS_CONDITION`, `HAS_EXCEPTION`, `APPLICABILITY_ASSESSMENT`, `INCORPORATES_STANDARD`, `AMENDS`, `REPEALS`, `SUPERSEDES`) need a source span.
3. A binding predicate can be approved only from a source whose legal status is `codified`. A proposed rule, guidance, a voluntary standard or an unknown status stops at `reviewed`.
4. The creator of an assertion cannot review, approve or reject it. Review needs the reviewer or approver role; approval needs the approver role and a prior review.
5. Advisory predicates (`POTENTIALLY_SUBJECT_TO`, `ADDRESSES_RISK`, `SUGGESTED_EVIDENCE`, `HAS_SUMMARY`, `MITIGATES_RISK`) may be approved as suggestions and stay flagged as advisory.
6. An approved assertion is tied to one exact text. If a later snapshot shows different text for that provision, it is reported with `stale_grounding: true` until it is re-reviewed.

**Enforcement** is deliberately repeated:

| Layer | What it enforces |
|---|---|
| Python (`review/workflow.py`) | every rule above |
| SQLite (`migrations/0001`) | append-only tables, allowed status values, span/quote consistency, the `approved_assertions` view |
| SHACL (`ontology/shapes.ttl`) | exported RDF: reviewer and approver present, separation of duties, grounding for binding claims, codified source, date order |

## Consequences

- `stale_grounding` is conservative: any change to a section flags every approved assertion on it, even if the quoted sentence is unchanged. Narrowing this to the quoted paragraph is future work.
- Actors and roles are plain strings. There is no authentication; the role check is only as good as the caller. Authenticated roles belong with the API (not built).
- SHACL checks shape, not legal correctness, and the SQL layer does not enforce transition order: a direct SQL insert could record an illegal transition. Only the Python layer is complete.
