# ADR 0021 — Image markers, appendices as provisions, and one store rebuilt from raw

Status: accepted for the twentieth session (2026-12-04). The owner asked for it: "Fix the image gap and bring appendices into scope."

## Context

The cross-title pilot (session 19) found two defects in what the parser keeps. An image in the eCFR XML (a formula or a figure, `<img>`) was dropped with no trace, so the stored text of 16 sections was incomplete and did not say so. An appendix (`DIV9`) was skipped with a warning; seven exist in parts 141, 164 and 395, and some hold operative material.

Fixing either changes stored text. ADR 0013 refuses that in place: a version ID is a hash of heading and text, and an in-place change would alter what was observed. It names the only route: a new store, by a person's decision. The owner has now decided. No assertion in either store had been reviewed (all were pattern-matched candidates), so nothing human is lost by a rebuild.

## Decision

**An image becomes a marker in the text, and a warning.** Parser 1.3.0 writes `[image not reproduced: <file name>]` where the image stood. Only a plain file name is copied from the source attribute; anything else becomes `unnamed`, so no address enters stored text. Each provision with an image gets one parse warning and `image` in `non_paragraph_content`. The marker says that something is missing; it does not say what. Nothing reads, describes or transcribes an image.

**A line break inside a paragraph is a space.** `<br>` used to join the words on either side.

**An appendix is a provision of kind `appendix`.** Its ID is `/us/cfr/t<T>/pt<P>/app/<slug of its designation>`, built by `ids.cfr_appendix_id` from the source's own `N` attribute ("Appendix A to Subpart C of Part 141"); its citation is `<T> CFR <designation>`; its parent is the part. It is versioned, observed, searched and shown like a section. An appendix outside a part, or with a designation that does not begin with "Appendix", is skipped with a warning.

**Appendix text is unstructured.** Headings, paragraphs, extracts and table rows are kept in order as blocks with their byte offsets, but no block gets a paragraph ID or path, and `hierarchy_reliable` is false. Appendix numbering ("1.1", "(a)", "Step 2") follows no single scheme and guessing would invent structure. The consequence is deliberate: the candidate generator, which cites paragraphs, produces nothing from an appendix.

**The `provisions` table is widened by a table rebuild** (migration 0006). SQLite cannot alter a CHECK constraint, and other tables refer to `provisions`. A migration whose first line is `-- regkg: rebuilds-a-table` is run with foreign-key enforcement suspended, in one transaction, and committed only if `PRAGMA foreign_key_check` finds nothing and `PRAGMA integrity_check` says ok; otherwise it is rolled back and the store refuses to open. Every row is copied unchanged and both append-only triggers are created again. This is the only kind of migration that is not purely additive, and the marker makes it explicit.

**A change-log row for an appendix is named.** `reconcile` gives it the appendix's provision ID. Its `event_key` therefore differs from the one computed before (86 rows in the pilot parts' logs). No link or assertion referred to those keys.

**One store for all 14 parts, rebuilt from raw.** `adopt-raw <other working directory>` copies another raw store's artifacts (each re-hashed) and retrieval records, and its staged Federal Register runs; `rebuild-store` replays them with parser 1.3.0 into an empty store; `rederive-part` writes a part's committed records again with no network (its Federal Register client refuses every request). The store is `var/all`. The earlier `var/corpus` and `var/xtitle` are left as they were.

## Consequences

- 43 sections have new version IDs because a marker or a space was added (2 sections in 21 CFR 801, 32 in 40 CFR 141, 8 in 42 CFR 493, 1 in 49 CFR 395); 879 of the 948 earlier version IDs are unchanged. Candidates on changed text have new IDs; totals are the same (584 and 2,538). Nothing was reviewed, so nothing needs re-review.
- Retrieval baselines were re-measured for all 14 parts on the one 979-version index. They are not comparable with the earlier files, which were measured on an 8-part and a 6-part index.
- Manifests gain an `appendices` count; `sections` counts sections only.

## Not solved

- An image's content is still absent. A section with a marker is known to be incomplete, not complete.
- Subscripts and superscripts are flattened into the neighbouring word ("NO3", a footnote mark glued to a word). A comparison of source words with stored words found no word missing, but this is not a faithful rendering.
- Paragraphs of an appendix cannot be cited individually, so no assertion can quote one by paragraph.
- Tables are rows of cells joined by " | "; spans and nested headings are not modelled.
- The 56 sections kept as unstructured text are unchanged.
- An image marker is not a review. Nobody has compared any section with the eCFR's own rendering.
