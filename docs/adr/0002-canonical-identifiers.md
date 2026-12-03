# ADR 0002 — Canonical identifiers

Status: accepted for the first sprint (2026-12-03)

## Context

v0.1 identifiers are hashes of labels. A rename makes a new entity; the same label in two jurisdictions collides.

## Decision

Use three kinds of identifier, each where it is strong.

| Thing | Identifier | Example | Why |
|---|---|---|---|
| Provision | citation-derived path | `/us/cfr/t21/s803.10`, `/us/cfr/t21/pt820`, `…/s803.10/a/1/i` | Stable under heading changes; resolvable from a plain citation |
| Provision version | provision ID + content hash | `/us/cfr/t21/s803.10@sha256:<24 hex>` | Same text always gets the same ID, in any ingestion order |
| Raw artifact | SHA-256 of the bytes | | Integrity and deduplication |
| Assertion | hash of the claim (subject, predicate, object, scope, jurisdiction, version, span, method, supersedes) | `asrt_<20 hex>` | Re-proposing an identical claim is idempotent; review state is not part of identity |
| Entity without a citation (industry, authority, non-CFR instrument, source) | minted once in a registry | `regkg:authority/us/fda` | Renames add an alias; merges add a redirect; the ID never changes |

The path form follows the style of USLM identifiers. USLM documents `/us/usc/…` paths; a `/us/cfr/…` form is our extrapolation, not a published standard.

The version hash covers heading plus text. A heading change is a new version of the same provision. Editorial notes and citation notes are stored but not hashed.

Paragraph IDs are derived by the parser from designators. A paragraph gets an ID only when its position is unambiguous; otherwise the section is marked `hierarchy_reliable = false` and the paragraph has no ID.

**Renumbering and redesignation.** When a section is renumbered, the old and new citations are different provisions. The link between them is a reviewed assertion, not shared identity, so an unreviewed judgement is never baked into an ID.

**Registry.** `data/canonical/entity_registry.csv` is append-only and is the source of truth for minted IDs. `legacy_id_map.csv` maps every v0.1 node ID to its canonical ID and, where the seed reference parses as a plain CFR citation, to a part-level pointer. The pointer is copied from the seed and is not a verified provision link.

## Alternatives considered

- **Opaque UUIDs for provisions.** Rejected: a provision already has an authoritative public name, and a second key would need a lookup for every citation.
- **Version ID with a date (`@2026-02-04`).** Rejected for the primary key. The date a source shows a change and the date it took legal effect can differ, and an ID containing one of them would assert it. Dates are separate facts (ADR 0003).
- **ULIDs for assertions.** Reasonable, and better for ordering. Content hashes were chosen because idempotent re-proposal mattered more in a fixture-driven sprint. Revisit when assertions are created concurrently.

## Consequences

- Two instruments can point at the same part (HIPAA Security and Privacy Rules → `/us/cfr/t45/pt164`); the map is many-to-one by design.
- Six seed instruments have no CFR pointer. The resolver refuses rather than guesses.
- Text that reverts to an earlier wording reuses the earlier version ID. Timelines therefore come from observations, not from version IDs.
