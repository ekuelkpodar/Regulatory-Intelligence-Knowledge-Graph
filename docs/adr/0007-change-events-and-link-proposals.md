# ADR 0007 — Change events, amendment pointers and link proposals

Status: accepted for the second session (2026-12-03)

## Context

Reconciling the Federal Register with codified text needs three kinds of record that the first sprint did not have: what the eCFR's change log says changed, what the eCFR itself says about pending amendments, and which final rules might be the cause of a change. Running the parser on a real corpus also showed that the eCFR's "Link to an amendment published at …" pointers were being stored as provision text, so a section appeared to change on the day a rule was published.

## Decision

- **Change events** are stored as the source reports them, one row per change-log row, `staged`, append-only. Their dates stay on the event and are not copied into `dated_facts`: they are source bookkeeping, and the log names sections that no snapshot contains.
- **Amendment pointers are not provision text.** The parser (1.1.0) classifies the `XREF` element as a note. The store keeps it per observation in `amendment_links` and leaves it out of the version's notes, because the same text is seen with and without one. A pointer therefore never creates a version.
- **A link proposal is not an assertion.** `AMENDS` is a binding predicate and needs a quoted span from the source; the evidence for a link is in the rule's amendatory text, which is not ingested. Proposals live in `link_proposals`, list every candidate with its basis, select none, and can only be `staged`. A reviewer who confirms one creates the `AMENDS` assertion through the review workflow.
- **Proposals are per part and amendment date**, since a Federal Register document names parts, not sections. Each lists the change events it covers.
- **Three bases are recorded separately**: published effective date within the tolerance, publication date within the tolerance, and an eCFR pointer citing the document. The first is the rule in the design; the other two are evidence a reviewer will want, and are not allowed to change the effective-date count.
- **The corpus manifest is committed; the text is not.** A manifest is derived from the local stores, so it cannot list something that was not fetched and parsed.
- **HTTP 404 on a planned snapshot is "unavailable", not a failure**, and is not requested again by default. Any other failure, including the eCFR's intermittent 403, leaves the build incomplete.

## Consequences

- Section versions recorded by parser 1.0.0 from text that contained a pointer would differ from 1.1.0 versions. No such store was kept: the only real-text store before this change was local and has been rebuilt.
- A change whose only effect is a pointer appearing or disappearing is visible in the change log and in `amendment_links` but not in `diff`. `compare_log_with_text` reports these separately.
- Matching a pointer to a document is approximate until the stager records page ranges.
