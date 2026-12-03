# ADR 0012 — Source notes per observation; parser upgrades by rebuild, for now

Status: accepted for the tenth session (2026-12-03). The rebuild decision is replaced by ADR 0013

## Context

The eCFR change log listed § 801.55 on 2017-06-07. The section's text was identical on both sides of that date. The raw XML differed only in the bracketed citation note under the section. The store kept notes once per version, as first seen, so the change the source reported was in the raw files and nowhere else. The same would happen to an effective-date note, which matters more.

Separately, four section versions had no paragraph structure because the parser did not read a heading that runs into the next level ("(a) Heading—(1) Heading."). Fixing the parser does not change those rows: a version is written once.

## Decision

- **Keep every note of every observation** in `observation_notes` (migration 0003, append-only): provision, snapshot date, artifact, parse run, position, kind, verbatim text. Pending-amendment pointers stay in `amendment_links`.
- **A note never creates a version.** The version ID is still a hash of heading and text. `as_of` returns the notes its observation showed as `observed_notes`.
- **A logged note change is named as one.** `compare_log_with_text` lists a logged section whose text is the same and whose notes differ under `in_log_with_only_a_note_change`, and no longer counts it as a disagreement.
- **Backfill by replay.** `record_snapshot` adds notes to a parse run that has none and changes nothing else, so `rebuild-store` on an older store fills the table. A second replay adds nothing.
- **Parser 1.2.0**: an italic heading closed by an em dash, or ending in a colon, may be followed by a designator. The resolver still requires that designator to be a valid next one.
- **A parser upgrade that changes paragraph structure is applied by rebuilding the store from raw** and re-extracting candidates. Version IDs, manifests and hashes are unaffected; `verify-corpus` confirms it.

## Consequences

- The change log agrees with the ingested text on every comparable date in all eight parts.
- Rebuilding discards assertions and review decisions. That is acceptable today only because none is reviewed. Before the first review decision, paragraph structure needs to be recorded per parse run, or decisions need a migration path (open question 33).
- The colon form rests on one section (§ 801.62). A person has not compared any of the four newly structured versions with the eCFR rendering.
- The version's own `notes` column is now redundant with the first observation's notes. It is kept: the store is append-only.
