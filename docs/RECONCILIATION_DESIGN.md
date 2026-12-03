# Reconciling Federal Register documents with codified text — design

Status: design only. Nothing in this document is implemented beyond the staging fields and the `dated_facts` table it refers to.

## The problem

A final rule in the Federal Register says what will change in the CFR and when. The eCFR later shows the changed text. The two are published by different processes and do not join cleanly:

- A Federal Register document lists the CFR **parts** it affects, not sections.
- `effective_on` is a single date. A rule can have several effective dates, one per amendatory instruction, and compliance dates that appear only in free text.
- In a sample taken during research, `effective_on` was empty on about 9% of final rules and filled in on 42 of 903 proposed rules. It cannot be used to decide what is law.
- The date the eCFR assigns to a change can differ from the Federal Register effective date. For the 2026 rewrite of 21 CFR part 820 the two were two days apart, and the eCFR showed an intermediate state of § 820.3 in between.
- Corrections, delays, stays and withdrawals arrive as later documents. Corrections issued by the Office of the Federal Register are linked; corrections issued by an agency are not.

These observations come from live API responses on one day (2026-12-03). The official field definitions could not be read, because the documentation pages refused automated access. Treat them as findings to confirm, not as specification.

## Principles

1. Publication metadata is never law in force. A staged document has `treat_as_effective_law: false`, always.
2. Codified text comes from a text source (eCFR snapshot, later the annual CFR), never from an amendatory instruction interpreted by software.
3. Every date keeps its own source. No date is derived from another.
4. A link between a Federal Register document and a provision version is a claim, so it goes through the same candidate → reviewed → approved workflow as any other.
5. Disagreement between sources is recorded and shown, not resolved silently.

## Records

Already in place:

- staged document: `document_class`, `is_proposed`, `effective_on_as_published`, `compliance_date` (always null: the API has no such field), `reconciliation_status` (`not_started` for final rules);
- `dated_facts`: one row per sourced date, kinds `fr_publication`, `legal_effective`, `compliance`, `ecfr_amendment`, `ecfr_issue`, `removal_effective`, each starting as `staged`.

To add:

- **change event** — one row per section-level change reported by the eCFR change log: provision, amendment date, issue date, whether it is substantive, whether it is a removal;
- **candidate link** — an `AMENDS` assertion from a Federal Register document to a provision version, with the evidence used to propose it.

## Proposed procedure

1. **Stage** final rules for the parts in scope (done by the stager).
2. **Discover changes** from the eCFR change log for each part (`ecfr.discover`), and store each row as a change event with `ecfr_amendment` and `ecfr_issue` dated facts.
3. **Snapshot** the part on each amendment date and on the day before, and ingest both. The store's diff then gives the exact text change.
4. **Propose links.** For each change event, list final rules that name the part and whose published effective date falls within a tolerance window of the amendment date. Start with ±7 days and measure. Zero candidates and more than one candidate are both sent to review as such; nothing is auto-selected.
5. **Review.** A reviewer confirms the link against the rule's amendatory text and records the legal effective date, and any compliance dates, as dated facts with the Federal Register citation as the source.
6. **Flag conflicts.** Where the reviewed effective date and the snapshot disagree, `as_of()` already reports a `source conflict` caveat.
7. **Follow-ups.** Corrections, delays, stays and withdrawals are staged like any document. Linking them to the rule they modify is a reviewed assertion. Until reviewed, a rule with a later document naming the same docket or RIN is shown with a warning.

## What is deliberately not attempted

- Parsing amendatory instructions ("Revise § 820.1 to read as follows") into text edits. It is error-prone, and the eCFR snapshots already contain the result.
- Deciding compliance dates from free text without a reviewer.
- Treating a proposed rule's text as a future version of a provision. Proposals are staged and visible, and stop there.

## Open points

- The right tolerance window, and whether it should depend on the agency.
- Which source is authoritative when the eCFR and the Federal Register disagree on a date. The working assumption is that the Federal Register document governs the legal effective date and the eCFR governs what its own snapshots contain; this needs confirmation from someone qualified.
- Whether the annual CFR edition on GovInfo should be ingested as the official checkpoint for each year. It uses a different XML schema that the current parser does not read.
- Full text of Federal Register documents: the API's own full-text links refused automated access during research; GovInfo's copies did not.
