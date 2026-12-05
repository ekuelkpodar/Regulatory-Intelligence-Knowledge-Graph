# ADR 0023: The seed explorer's page title is renamed; the supplied files are not

Status: accepted, twenty-second session (2026-12-05).

## Context

The owner asked for "Applied Insight" to be removed from the project's name. Two living files were renamed in the twenty-first session. Four more carried the name: the seed `explorer.html`, its template, the handoff specification and the copies under `docs/handoff/`. Tests held all of them byte for byte to what was supplied.

## Decision

- `explorer.html` and `scripts/explorer_template.html` are living files. Their page title is now "Regulatory Intelligence Knowledge Graph". The name occurred nowhere else in them.
- `docs/handoff/` and `Regulatory_Intelligence_Claude_Handoff.md` are records of what was supplied, checked against the supplied `SHA256SUMS.txt`. They are not edited. A reader who finds the old name there is reading a historical document.
- `tests/fixtures/baseline/v0.1_expected.json` keeps the supplied file's hash beside the new one, with both titles. The test regenerates the page from the seed, puts the supplied title back and requires the supplied bytes and hash. So the page is still shown to be the supplied v0.1 file, with one named difference.

## Consequences

- The seed layer's reproducibility claim is unchanged for the seed and the exports, and is now "identical except the title" for the page.
- Any further deliberate difference must be named in the expected file the same way; a test that only compared the new hash would let the page drift.
