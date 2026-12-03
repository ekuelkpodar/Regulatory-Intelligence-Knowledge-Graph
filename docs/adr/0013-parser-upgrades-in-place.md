# ADR 0013 — A parser upgrade adds a structure; it does not rebuild the store

Status: accepted for the eleventh session (2026-12-03). Replaces the last decision of ADR 0012.

## Context

ADR 0012 applied parser 1.2.0 by rebuilding the store from raw. A rebuild discards assertions and review decisions, so that was only acceptable while nothing was reviewed. The first review decision would have made every later parser improvement a choice between losing human work and living with a known parsing defect.

A version row is written once and holds the paragraph structure of the parser that first saw the text. The version ID is a hash of heading and text and does not depend on that structure.

## Decision

- **A newer parser's reading of a stored artifact is a new record** in `version_structures` (migration 0004, append-only): version, parser version, paragraphs, whether the hierarchy is reliable, parse run. The structure in force is the latest one; `get_version` returns it and says which parser it came from. `structure_history` returns all of them.
- **In place means paragraph structure only.** Replaying an artifact with a different parser version compares what it reads with what is stored. Same sections and same text hashes: a parse run and any changed structures are added, and nothing else is touched. Anything else raises `ReparseError` and writes nothing. A parser change that alters text needs a new store and a decision by a person.
- **`rebuild-store` is the upgrade command.** On a store that holds the artifacts it reports `reparsed_snapshots` and `versions_restructured`.
- **Assertions are never rewritten.** `structure-changes` lists each assertion on a restructured version as unaffected (its paragraph exists with the same character span) or for re-review (its paragraph is gone, or covers a different span). An assertion keeps its paragraph ID, quote and status either way.
- **Projections read the structure in force**: search index, graph export, candidates, reference check, explorer. The manifest names the parser whose reading is in force.

## Consequences

- Checked on real data: the store built by parser 1.1.0, upgraded in place, has the same structure in force for all 240 versions as a store rebuilt from raw with 1.2.0, and candidate extraction on it yields the same IDs as the committed files.
- A paragraph ID in an old assertion can name a paragraph the current structure does not have. Anything that resolves paragraph IDs must expect that; the report exists so a person sees it.
- Structure rows are compared without byte offsets, which belong to an artifact and not to the text.
- A re-review flag from this report is not recorded in the review history. It is a report, like the impact report; recording it would be a reviewer's act.
- Candidates on paragraphs that only the new structure has are created by running `extract-candidates` again. Candidates on paragraphs that no longer exist stay in the queue, flagged by the report, until a reviewer rejects them.
