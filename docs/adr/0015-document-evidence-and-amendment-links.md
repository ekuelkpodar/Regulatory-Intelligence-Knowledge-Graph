# ADR 0015 — Claims about an amending document quote that document

Status: accepted for the fourteenth session (2026-12-03). Reversible: one additive table, three predicates, no change to any existing record.

## Context

Reconciliation step 5 ends with a person recording that a final rule amended a provision, and the dates the rule states. `AMENDS` was already a binding predicate, so it needed an exact quote, and an assertion could quote only a provision version. The proof of a link is not in the CFR text. It is in the rule: the amendatory instruction that names the section, and the DATES statement. Since the thirteenth session those texts are held in the raw store (ADR 0014). Open question 38 asked how to record the link.

## Decision

- **A separate evidence table** (`document_evidence`, migration 0005). One row is one exact quote from the text of a held raw artifact: artifact hash, how the text is produced from the bytes, the text's hash, start, end, quote, the document's number and class, and a role (`amendatory_instruction`, `dates_statement`, `other`). The `assertions` table is unchanged; its span still means a span of a provision version.
- **Evidence is part of the claim.** Rows are written in the same transaction as the assertion and never later. They enter the assertion ID, so the same claim with another quote is another assertion. An assertion without document evidence has the ID it always had.
- **Nothing is taken on trust.** Creating the claim re-reads the bytes (the raw store re-hashes them), checks the page is the document it is said to be (ADR 0014's check), rebuilds the text, and compares the quote at the offsets. Approval does all of it again. A workflow without a raw store can neither create nor approve such a claim.
- **Three document-grounded predicates**: `AMENDS` (subject: the document, `/us/fr/doc/<number>`; object: the provision), `HAS_EFFECTIVE_DATE` and `HAS_COMPLIANCE_DATE` (object: the date; scope: the provisions covered, or the whole document). They require document evidence and refuse a provision span. Every other predicate refuses document evidence: a rule's preamble or instruction never grounds an obligation.
- **Only a final rule supports them.** A proposed rule is refused when the claim is created. The source status is `codified` when the person names the provision version they say resulted, otherwise `final_rule_not_yet_codified`; both can be approved. Neither is inferred by code.
- **A date is a person's reading.** `propose-date` stores the date it is given with the passage it was read from. No code reads a date out of the passage; a passage that does not contain the year gives a warning and nothing more. An `AMENDS` claim carries no date.
- **Same workflow, same people.** `propose-link` and `propose-date` create a `candidate` under the person's name, check by default and write only with `--commit`. Review and approval use `decide`, the review packet and the worksheet, unchanged in their rules: the creator cannot review, an approver approves. The worksheet's quote hash covers the document quote.
- **Warnings never block and never clear.** A quoted passage without the section number, no change event named, later staged documents on the same docket. No warning is not a finding that the link is right.
- **Projections.** RDF: `regkg:DocumentEvidence` nodes, a `regkg:DocumentGroundedPredicate` class, and SHACL rules for them; the two existing rules about provision grounding and codified text now exempt that class and nothing else. Graph CSV: an `FrDocument` node, `QUOTES_DOCUMENT` and `ASSERTION_OBJECT` edges, approved and unapproved apart as before. Explorer: an approved link is shown under the section it amends; unapproved ones remain a bare count.

## Not decided here

- Approved dates are not copied into `dated_facts` and do not yet appear in `as-of` answers (question 41).
- A change event is named by its row number in the store, which a rebuilt store would number differently; the claim's scope also keeps the amendment dates (question 42).
- Removals, corrections, delays and stays have no predicate of their own. A follow-up document is still only a warning (question 43).
- The document class comes from the Federal Register API's metadata, which is staged and unreviewed (question 44).

## Consequences

- Step 5 can now be done and recorded end to end. No link and no date has been recorded for the real corpus: that needs a reviewer, and code must not do it.
- A claim's evidence depends on the raw store being kept. If an artifact is lost, approval is refused; an already approved claim stays approved and is not re-checked on read.
- The quote is from GovInfo's HTML rendition, which is not the official edition (question 39).
