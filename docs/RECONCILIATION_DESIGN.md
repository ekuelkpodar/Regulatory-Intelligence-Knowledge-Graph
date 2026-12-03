# Reconciling Federal Register documents with codified text — design

Status: steps 1–4 are implemented (`src/regkg/reconcile.py`, `src/regkg/corpus.py`) and were run on 21 CFR parts 803 and 820 on 2026-12-03; results are in `data/corpus/README.md`. Steps 5–7 are not implemented: no link has been reviewed.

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

Added in migration `0002`:

- **change event** — one row per row of the eCFR change log: provision, amendment date, issue date, whether it is substantive, whether it is a removal. The two dates are columns of the event, not `dated_facts` rows, because the log names sections that no snapshot contains and `dated_facts` requires a known provision;
- **amendment link** — the eCFR's own pointer on a part or section while an amendment is pending ("Link to an amendment published at 89 FR 82945, Oct. 15, 2024."), kept per observation;
- **link proposal** — for one part and one amendment date, the final rules that might explain the change, with the basis for each. A proposal is deliberately *not* an `AMENDS` assertion: that predicate needs a quoted source span, and the evidence for a link is in the rule's amendatory text, which is not ingested. A reviewer creates the assertion.

## Proposed procedure

1. **Stage** final rules for the parts in scope (done by the stager).
2. **Discover changes** from the eCFR change log for each part (`ecfr.discover`), and store each row as a change event with `ecfr_amendment` and `ecfr_issue` dated facts.
3. **Snapshot** the part on each amendment date and on the day before, and ingest both. The store's diff then gives the exact text change.
4. **Propose links.** For each amendment date of a part, list final rules that name the part and whose published effective date falls within a tolerance window of the amendment date. Start with ±7 days and measure. Zero candidates and more than one candidate are both sent to review as such; nothing is auto-selected. As built, proposals are per part and date rather than per change event, because a Federal Register document names parts, not sections; two further bases are recorded but kept separate from the effective-date count: the publication date falling in the window, and an eCFR amendment pointer citing the document.
5. **Review.** A reviewer confirms the link against the rule's amendatory text and records the legal effective date, and any compliance dates, as dated facts with the Federal Register citation as the source.
6. **Flag conflicts.** Where the reviewed effective date and the snapshot disagree, `as_of()` already reports a `source conflict` caveat.
7. **Follow-ups.** Corrections, delays, stays and withdrawals are staged like any document. Linking them to the rule they modify is a reviewed assertion. Until reviewed, a rule with a later document naming the same docket or RIN is shown with a warning.

## What is deliberately not attempted

- Parsing amendatory instructions ("Revise § 820.1 to read as follows") into text edits. It is error-prone, and the eCFR snapshots already contain the result.
- Deciding compliance dates from free text without a reviewer.
- Treating a proposed rule's text as a future version of a provision. Proposals are staged and visible, and stop there.

## What the first run showed (2026-12-03, two parts, eight changes)

- On every date where both snapshots exist, the sections named by the change log are exactly the sections whose text or amendment pointer changed.
- The eCFR logs a "change" on the day a rule is **published** when it adds its pointer to the affected section, well before the rule takes effect. Two of the eight changes are of this kind. The effective-date rule finds no candidate for them, correctly: nothing took effect.
- The effective-date rule gives exactly one candidate for four of eight changes, none for two (the pointer-only changes) and two for the remaining two (a rule and its later correction share an effective date).
- A pointer cites the page of the amendatory instruction, not the first page of the document, so matching a pointer to a document needs the document's page range. Only the first page is staged today; the match is by volume, publication date and "at or after the first page". **Since the seventh session the page range is staged**, and a pointer matches only a document whose range contains the cited page.
- Eight changes are far too few to choose a tolerance. ±7 days is still a starting value, not a finding.

## Open points

- Whether a pointer-only change should be a change event at all, or a separate kind of event.

- The right tolerance window, and whether it should depend on the agency.
- Which source is authoritative when the eCFR and the Federal Register disagree on a date. The working assumption is that the Federal Register document governs the legal effective date and the eCFR governs what its own snapshots contain; this needs confirmation from someone qualified.
- Whether the annual CFR edition on GovInfo should be ingested as the official checkpoint for each year. It uses a different XML schema that the current parser does not read.
- Full text of Federal Register documents: fetched from GovInfo since the thirteenth session (ADR 0014). Step 5 now has its evidence in one packet. Since the fourteenth session a person can record the result (ADR 0015): `propose-link` and `propose-date` create candidates that quote the rule by raw-artifact hash and offsets, and the usual review and approval follow. None has been recorded for the real corpus.

## Follow-ups as built (seventh session, 2026-12-03)

- `reconcile.follow_ups` lists, for each staged final rule, later staged documents that share a docket ID or RIN with it, or that the source's own correction fields tie to it. Each entry records which identifiers are shared and which of *correction*, *delay*, *stay*, *withdrawal* appear in the publisher's action line or title. Nothing is linked.
- A link candidate that has such later documents carries their numbers and a warning; the change digest and impact report repeat it.
- `reconcile.proposed_rules` lists staged proposed rules naming the part. They are never candidates.
- Observed on the two pilot parts (rules and proposed rules, 2016 to 2026-12-03): part 803, 9 documents (6 rules, 3 proposed); part 820, 7 documents (4 rules, 3 proposed). Two rules have a later document: the 2024 quality-system final rule (2024-01709) is followed by 2024-23701, whose action line reads "Final rule; correction."; the 2018 malfunction-summary order (2018-17770) is followed by 2024-19414, an order modifying it, which matches none of the four keywords.
- The Federal Register's `correction_of` and `corrections` fields were empty for 2024-23701, an agency-issued correction. That agrees with the earlier finding that only corrections issued by the Office of the Federal Register are linked by the source; the docket and RIN are what found it.
- Staging the page range did not change which candidates are proposed for any of the eight changes.
- Part 803 has an open proposed rule (2026-08826, with a reopened comment period, 2026-15671). It is listed as a proposal and affects nothing else.

Limits: only documents staged under the same CFR part are searched; notices are not staged; a shared docket is a reason to read a document, not a finding about it.
