# ADR 0011 — NAICS as hash-checked reference data, not as applicability

Status: accepted for the sixth session (2026-12-03)

## Context

Phase 3 lists a NAICS crosswalk. The seed carries a free-text `naics_hint` per industry with no vintage, and nothing had checked those values. The project rule is that an industry code never decides legal applicability.

## Decision

- **Load one official vintage as reference data.** The Census 2022 workbook is fetched with `--live`, kept in the raw store, parsed with the standard library, and written as `data/reference/naics-2022.csv` with a manifest (URL, retrieval time, workbook hash, CSV hash).
- **Commit the CSV.** It is a short public code list that tests and checks need offline. The manifest records that its reusability is assumed, not confirmed.
- **Refuse what is not understood.** A workbook with another layout, a malformed code, an orphan code or a document type declaration is an error; a CSV that does not match its manifest will not load.
- **Sector ranges stay as published** ("31-33"). A two-digit code inside a range resolves to the range.
- **The seed check is an existence check.** It reports the official title beside the seed's industry label and makes no statement about fit. The seed file is not changed.
- **No link from codes to provisions, and no applicability operator on codes.** A code can be a fact in an assessment only through a reviewed condition, like any other fact.
- **Reference data stays out of the canonical legal store.** It is not law, has no versions of text, and needs none of that machinery.

## Consequences

- The "crosswalk" in the plan is still open: it needs an analyst to confirm each pairing and a reviewer for any rule that uses a code.
- Only the 2022 vintage is covered. Data coded to 2017 or earlier would need that list and a concordance.
- A new vintage is a new file; nothing is overwritten.
