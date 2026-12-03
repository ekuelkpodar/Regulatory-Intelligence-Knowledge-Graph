# ADR 0009 — Cited retrieval, cross-references and draft impact reports

Status: accepted for the fourth session (2026-12-03)

## Context

Phase 5 asks for a GraphRAG benchmark, temporal changes and reviewed impact assessments. There is still no reviewed content and no reviewer, so nothing that depends on judging an answer can be built honestly. What can be built is the part that needs no judgement: finding and citing evidence, measuring what is measurable, and showing which claims rest on text that changed.

## Decision

- **Retrieval returns evidence, never an answer.** `retrieve` gives paragraphs verbatim with citation, version, offsets and observation dates. The `answer` field exists and is always null, so a consumer cannot mistake evidence for a conclusion. Generation is deferred until a reviewed question set exists to measure it against.
- **Abstention is explicit and explainable.** No hit, or a best passage covering under half the question's content words, returns `abstained: true` with the reason. The threshold is a starting value.
- **Only current text is retrieved**: versions shown by the latest snapshot of each part.
- **Cross-references are a projection, not assertions.** "This paragraph mentions § 803.33" is a fact about the text. They are extracted deterministically in the standard written forms, computed on demand, and exported as `CITES` edges only when the target is in the corpus.
- **The first benchmark is self-supervised and labelled as such.** Each section heading is a query and its section the expected result, searched against paragraph text only. It needs no reviewer and measures something real but narrow. Committed results hold ranks and metrics, not query text.
- **An impact report is a draft.** It lists observed differences and every assertion grounded in replaced or removed text. All are flagged for re-review, including those whose paragraph is unchanged; the per-paragraph effect is information for the reviewer. Reporting never changes review state.
- **Neo4j is verified by a script, not by CI.** `scripts/neo4j_check.sh` starts a throwaway container, loads the export and compares counts. It needs Docker and is run by hand.

## Consequences

- Phase 5's gate ("reviewed impact assessments", a real benchmark) is not met. The mechanics are in place for when a reviewer exists.
- The measured baseline is modest (the right section first for 14 of 26 part 803 headings) and graph expansion added nothing on it. Both are recorded as they are.
- Loading into Neo4j found a real defect (backslash-escaped quotes in the CSV), which is why the loader claim was kept at "unverified" until it was run.
