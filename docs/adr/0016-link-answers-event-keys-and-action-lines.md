# ADR 0016 — Approved links in as-of answers, change events named by key, and a document's own ACTION line

Status: accepted for the fifteenth session (2026-12-04). Closes three of the four items ADR 0015 left open (questions 41, 42 and 44).

## Context

After ADR 0015 a link and a date could be recorded and approved, and then went nowhere: `as-of` answered from snapshots alone. A link named its change event by a row number, which a rebuilt store assigns afresh. And the rule that only a final rule supports a link rested on the staged class, which comes from the Federal Register API's `type`. Reading the 27 held documents showed that 6 of them, all typed "Rule", describe themselves in their own ACTION line as an availability of guidance, a notification of availability or an order.

## Decision

**As-of answers read approved claims directly.**

- `links.as_of` returns the store's observation unchanged and adds `confirmed_amendments`: approved `AMENDS` claims on the provision or on its part, each with the approved dates of the same document that name the provision or cover the whole document. The command `as-of` and the API's `/v1/provision` use it.
- Nothing is copied into `dated_facts` or any other table. A claim that is disputed leaves the answer on the next read; there is no derived record to go stale.
- An approved date for a document with no approved link to the provision is not listed. A date from another document is never attached to a link.
- Two disagreements are named as caveats and not resolved: the snapshot shows the resulting text before the approved effective date (the § 807.87 pattern), and the date has passed while no snapshot shows that text. `state` and `version` are never changed by a claim.
- Unapproved claims do not appear, not even as a count.

**A change event has a key.** `chg_` plus a hash of the fields that make two log rows the same event, which are the fields `record_change_events` already compares. A link stores keys. `propose-link --change-event` takes a key or, for convenience, a row number of the store at hand, and stores the key either way. The link packet prints keys.

**The ACTION line is copied, not classified.** `fr_text.header` returns the line as printed. A link or date claim keeps it in its scope, so a reviewer and an approver see what the document calls itself, and it is part of the claim's identity. A line that does not contain "final rule", or no line at all, gives a warning on the claim and a marked line in the link packet. It does not refuse the claim: an order can amend the CFR, and software should not decide which kinds of document can.

## Consequences

- An approved link is now visible where a reader asks what the text was on a date. With nothing approved, every answer says so in a note, and says that this is not a finding that nothing amended the provision.
- The 346 change events of the eight parts have 346 distinct keys, and the two local stores (the parser 1.1.0 store and the rebuilt one) give the same set.
- The staged class `final_rule` should be read as "typed Rule by the API". Six of 27 documents are not final rules by their own description; one of them appears as a link candidate, in part 801.
- The locator version is 1.1.0 and the committed text records were regenerated from the held pages, with no request.
- Still open: removals, corrections, delays and stays have no predicate of their own (question 43).
