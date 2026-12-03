# Open questions

Maintained across sessions. Each entry says what is currently assumed and what would settle it.

| # | Question | Current position | What would settle it |
|---|---|---|---|
| 1 | Which official source governs each document class? | Codified text: eCFR for point-in-time, annual CFR on GovInfo as the official edition (not yet ingested). Rule publication and effective dates: Federal Register. Dockets: Regulations.gov (not ingested). Bills vs statutes: Congress.gov (not ingested) | A written source policy reviewed by counsel; ingestion of one annual CFR volume to compare against eCFR |
| 2 | How are amendments and delayed compliance dates reconciled? | Design in `RECONCILIATION_DESIGN.md`; dates stored as separate sourced facts; no implementation | Build steps 2–5 of that design for 21 CFR parts 803 and 820 and measure how many changes link cleanly |
| 3 | How do canonical identifiers survive renames, renumbering and agency changes? | Renames: heading is not in the ID. Agency changes: registry alias or merge. Renumbering: two provisions joined by a reviewed link (ADR 0002) | A real redesignation case worked through end to end |
| 4 | What is the smallest expert-reviewed gold dataset for the pilot? | Not started. Research suggests 21 CFR part 803 first (clear actors, deadlines, exemptions) | A qualified reviewer, and a decision on size; nothing in the repository has been reviewed by an expert |
| 5 | Which standards can be indexed legally? | Assume none can be copied. ISO 13485 is incorporated by reference into part 820 and is copyrighted: store the reference and edition, not the text | Licence review per standard |
| 6 | How are graph and search indexes regenerated from the canonical store? | RDF export exists and is deterministic. No Neo4j or search projection yet | Implement the property-graph export and run it against a real Neo4j instance |
| 7 | What evidence is required before a company-specific applicability assessment can be reviewed? | Undefined. The engine returns `unknown` for any missing fact and marks every result as needing human review | A fact schema with required provenance per fact, agreed with reviewers |
| 8 | Why does the eCFR date the part 820 rewrite two days after the Federal Register effective date? | Unknown. Recorded as an observation | An answer from the Office of the Federal Register, or their documentation read in a browser |
| 9 | Are the eCFR and Federal Register API field meanings as inferred? | Inferred from responses; the documentation pages refused automated access | A person reading the developer documentation and confirming or correcting `reports/` |
| 10 | Is the original v0.1 archive recoverable? | Not supplied; baseline reconstructed (see `BASELINE_AUDIT.md`) | The archive itself |
| 11 | What contact identity should the HTTP User-Agent carry? | A generic project string | A decision by the owner; some government APIs ask for contact details |
| 12 | Should a change to any part of a section flag every approved assertion on it? | Yes for now (conservative) | Reviewer feedback on noise once real assertions exist |
