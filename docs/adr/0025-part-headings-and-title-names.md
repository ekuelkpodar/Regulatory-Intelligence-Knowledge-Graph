# ADR 0025: Part headings and title names

Status: accepted, twenty-fifth session (2026-12-17).

## Context

The owner asked for the pages to show the names of parts and titles ("Quality Management System Regulation", "Food and
Drugs") beside the numbers. The store held neither, and a projection may hold nothing the store does not, so the pages
showed numbers only.

Both names are in material already held:

- A part's heading stands in every artifact that holds the part (`<HEAD>PART 820—…</HEAD>`). The parser already read it
  and the store dropped it.
- A title's name is not in a part's artifact. It is in the source's own list of titles (`titles.json`), a copy of which
  the raw store holds since the twenty-third session.

## Decision

1. **Migration 0007, additive.** `part_headings` keeps a part's heading verbatim for each observation (part, snapshot
   date, artifact, parse run), like `observation_notes`. `title_names` keeps a title's name with the artifact it was
   read from and the date that list gives for itself. Both are append-only.
2. **A heading never makes a version.** It is a label around the text. The source can change it (it did for 21 CFR part
   820); `part_heading_history` shows each run of equal headings with the first and last snapshot that showed it. Those
   are observation dates.
3. **No parser version change.** The parser's output for text and paragraph structure is untouched; the store now keeps
   one more field it already received. A run recorded before headings were kept gets them when its artifact is replayed
   (`rebuild-store`), exactly as the notes were backfilled, and nothing else is written.
4. **Title names are read only from a held copy of the source's list.** `rebuild-store` records them when it meets one.
   Nothing fetches the list for the purpose; a title no held list names has no name, and the page shows its number.
5. **The pages show the names as written.** The page leaves off only the repeated "PART 820—" at the front of a part's
   heading; the stored heading keeps it. The case is the source's (part headings are printed in capitals): it is not
   changed, because an automatic change would get abbreviations wrong.

## Consequences

- The newest heading is what a page shows; an older one is in the store and not yet on a page.
- The search index, the graph, the RDF export and the API do not carry the names yet.
- A part added later gets its heading with its first snapshot. A title outside the held list gets no name until a newer
  list is held.
