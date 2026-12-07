# ADR 0022 — Raised and lowered text, and finding amendatory instructions by their printed form

Status: accepted for the twenty-first session (2026-12-04). The owner asked for both.

## Context

**Scripts.** The eCFR XML marks superscripts (`sup`, `SU`) and subscripts (`sub`). Parser 1.3.0 dropped the markup and kept the characters, so "10<sup>3</sup>" was stored as "103", a footnote mark joined the word before it, and "CT<sub>99.9</sub>" read "CT99.9". The first of these changes a number.

**Instructions.** The Federal Register locator looked for amendatory instructions only after the words "is/are amended as follows" or "the following correction is made". For the six non-device parts it found instructions in 7 of 75 documents. Reading the 68 others showed two groups: 28 have no instruction mark at all (notifications, waivers, determinations, a delay, correction notes), and 40 have marks but open in other words ("EPA amends 40 CFR part 141 as follows:", "… as set forth below:", "adopts the interim final rule … with the following changes", or a bare "[Corrected]" heading). In two documents the usual words first occur inside an instruction, after the regulatory text has begun, so the start was placed too late.

## Decision

**Parser 1.4.0 writes a script the way plain text usually does.** A superscript is `^x`, a subscript `_x`. It is braced when it is more than one plain token or when a letter or digit follows directly, so that its end is never a guess: `10^3`, `CT_99.9`, `word^1`, `x^{n - 1}`, `H_{2}O`. An empty script leaves nothing. Nothing decides whether a superscript is an exponent or a footnote mark.

**This changes text, so the store was rebuilt** (ADR 0013), in the same working directory: the 1.3.0 store is kept as `var/all/canonical.parser-1.3.sqlite`, and a new `canonical.sqlite` was replayed from the same raw artifacts. No assertion was reviewed, so nothing human was lost.

**Locator 1.2.0 has a second way in that does not depend on wording.** The regulatory text also starts at a part heading, or a heading ending "[Corrected]" or "[Amended]", that is directly followed by a numbered instruction mark. Whichever start comes first in the document is used; the kind is recorded as `amendment`, `correction` or `instruction_marks`. A numbered mark anywhere else is still not an instruction. A mark printed as " 1. " or "13.Amend" is read like "1. ".

**`fetch-fr-text --held-only`** locates again in the texts already in the raw store. It needs no `--live`, is given no client, and reports a document it does not hold as `not_held` without recording anything against the source.

## Consequences

- 46 provisions have new version IDs (41 in 40 CFR 141); 894 of 979 IDs are unchanged; 980 versions (one appendix gained a version, because two snapshots that differed only in a script used to read the same). 5,043 raised and 400 lowered runs in 53 provisions. Candidate totals are unchanged (584 and 2,538).
- Instructions are located in 46 of the 75 documents (7 before). The 27 device documents read exactly as before. 28 of the remaining 29 have no instruction mark; one correction prints an unnumbered mark.
- Retrieval baselines were re-measured on the 980-version index.

## Not solved

- "Cl_2" does not match a search for "Cl2". Lexical search treats the mark as a separator.
- A script inside a table cell or heading is written the same way; nothing models the table.
- The locator still finds and never interprets: it does not say what an instruction does, and a document with no located instruction may still amend something.
- Nobody has compared the rebuilt text with the eCFR's rendering.
