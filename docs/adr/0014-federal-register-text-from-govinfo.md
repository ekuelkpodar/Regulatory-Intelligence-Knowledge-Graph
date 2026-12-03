# ADR 0014 — Federal Register text from GovInfo, located and not interpreted

Status: accepted for the thirteenth session (2026-12-03)

## Context

Reconciliation step 5 asks a reviewer to confirm a link "against the rule's amendatory text" and to record the legal effective date from the rule. The project held Federal Register metadata only. The Federal Register site's own full-text links answer automated requests with a redirect. GovInfo, run by the Government Publishing Office, serves each document as an HTML page with one `<pre>` block at a URL built from the publication date and document number.

## Decision

- **Fetch from GovInfo**, with `--live`, into the raw store, unchanged. Source ID `govinfo_fr_html`. One request per document, 1.5 seconds apart.
- **Check the page is the document.** The number in the page header and in its filing line must both equal the number asked for. Anything else is quarantined and never used.
- **Locate, by character offset**: the DATES statement, the sentence where the regulatory text starts (an amendment or a correction), the headings of the CFR parts amended, each numbered instruction with the sections and parts it names, and the section headings printed under each part.
- **Interpret nothing.** No date is read out of the DATES statement. No instruction is turned into an edit. A passage not found is reported as not found. The record stays `staged` and `treat_as_effective_law: false`.
- **Commit records without text** (`data/corpus/*.fr-text.json`): URL, hash, length, retrieval time, header facts, offsets.
- **`link-packet`** prints, per change, the possible causes with the rule's own DATES statement and its instructions for the part, verbatim. It selects nothing and records nothing. It is written under the working directory.

## Consequences

- A reviewer can now do step 5 without leaving the packet for most changes. Recording the result is still not built: an `AMENDS` assertion needs a quoted span, and assertions can only quote provision versions, not Federal Register documents (open question 38).
- The HTML rendition is not the official edition, and it is altered in transit in at least one way: e-mail addresses are replaced by a placeholder. The record says so.
- The locator rests on the layout of 27 documents. Three sentence forms had to be added after the first run. A document in another layout will be reported as having no instructions, which a reader could mistake for "amends nothing"; the packet says "was found", not "exists".
- Reuse of the text is assumed unrestricted as a U.S. Government work; unconfirmed. Only hashes and offsets are committed.
