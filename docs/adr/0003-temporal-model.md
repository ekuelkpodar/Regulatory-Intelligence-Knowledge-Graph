# ADR 0003 — Temporal model

Status: accepted for the first sprint (2026-12-03)

## Context

"What did this provision say on date D?" has several possible meanings, and official sources do not agree on the dates. During research for this sprint, the Federal Register gave 2026-02-02 as the effective date of the rewrite of 21 CFR part 820, while the eCFR dated the change 2026-02-04 and still served the old text for 2026-02-02 and 2026-02-03. The cause of the offset was not found.

An XML file also carries no reliable statement of when its text took effect.

## Decision

1. **Record observations, not validity.** Ingesting an artifact records that a source, asked for snapshot date D, showed version V. `first_observed` is when we first saw a text. It is never presented as an effective date; `history()` returns `effective_date: null`.
2. **Absence is derived.** Each ingestion records which parts the artifact fully covered. A section is absent at D when an artifact covering its part at D does not contain it. Nothing is written for absent sections, which makes every answer independent of ingestion order.
3. **Dates are separate, sourced facts.** `dated_facts` holds `fr_publication`, `legal_effective`, `compliance`, `ecfr_amendment`, `ecfr_issue` and `removal_effective`, each with a source and a reference, each starting as `staged`. No date is computed from another.
4. **Three-valued answers.** `as_of()` returns `present`, `absent` or `unknown`. It is `unknown` before the first covering snapshot, for a provision never seen, and when two artifacts for the same date disagree.
5. **Caveats are part of the answer.** A query between snapshots says which snapshot it used and when the next one is. A query after the last snapshot says the data may be stale. A sourced effective date that contradicts the snapshot produces a `source conflict` caveat; the snapshot's text is still what is returned.
6. **Two time axes.** Snapshot and fact dates are valid time. `recorded_at` on every row is transaction time. Nothing is updated in place.

## Consequences

- The store cannot answer "what was legally in force on D" by itself, and does not pretend to. It answers "what did the ingested sources show", and lists the reasons that may differ.
- Reconciling Federal Register effective dates with snapshots is a review task with its own design (`docs/RECONCILIATION_DESIGN.md`).
- Changes between two snapshots are invisible. Snapshot dates should be chosen from the source's own change log.
