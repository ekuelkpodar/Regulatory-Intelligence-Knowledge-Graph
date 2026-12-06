# ADR 0024: A site of pages, and the current text when the plan gives none

Status: accepted, twenty-third session (2026-12-06).

## Context

The owner asked for the explorer's "Selected federal parts" to work and chose to have all 154 remaining catalog parts loaded. Two things followed.

1. The one-page explorer carries every observed version of every section. For 14 parts it was 12 MB; for 168 it would be about 525 MB. The Worker that served it could carry 3 MB compressed.
2. `corpus.build` fetched a part only at each amendment date in the source's change log and the day before. For 21 CFR parts 54 and 56 every such date lies before the eCFR's retrievable history, so the build ended "complete" with no text.

## Decision

**Pages.** `build-site` writes a home page and one page per part. A part's page is the one-page explorer holding that part alone, so it keeps every guarantee of that page: text through text nodes only, no network load, approved assertions only, unapproved ones as counts, the standing statements, `noindex`. The home page holds counts, the list of parts, every section's citation and heading, and the Industries view, and no provision text.

Pages reach each other through relative file names carried in page data. The template follows a name only if it matches one fixed pattern (`index.html`, `../index.html`, or a lower-case name of letters, digits and hyphens ending in `.html`, optionally under `part/`), and the Worker looks up only the home page or a name of that form. A name is derived from the part ID and refused if it is not plain.

The pages are stored gzipped in a Cloudflare KV namespace and read by the Worker. Static assets were not available through the session's credential proxy, and the Worker's own size limit is too small.

**Current text.** When every planned date is unavailable and nothing failed, `corpus.build` reads the title's "up to date as of" date from the source's list of titles and takes one snapshot of the part at that date. The manifest lists it under the role `current_text_when_the_plan_gave_none`. If the date cannot be read the build is incomplete. A failed planned snapshot is never replaced this way.

## Consequences

- Search on the home page covers citations and headings. The text of a part is searched on its page. There is no search across the text of all parts.
- A publish replaces pages one at a time; for about a minute a reader can see a new page beside an old one.
- The largest page (40 CFR part 60) is 63 MB. It opens in a few seconds on a desktop browser; it was not tried on a phone.
- The current-text snapshot is an observation at a date we chose, not an amendment date. For those parts there is no earlier version to compare with.
- Parts with at least one planned snapshot do not get a current-text snapshot: their newest text is the one at the last amendment date, and nothing checks that the source shows the same today (open question).

## Alternatives not taken

- Splitting the one page by title or by industry: pages would still grow without bound, and a part selected by several industries would be copied.
- Loading part data on demand from one page: the template forbids network loads, and that rule is worth more than the convenience.
- Dropping older versions from the page: the version history is the point of the explorer.
