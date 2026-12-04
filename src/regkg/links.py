"""Recording that a Federal Register final rule amends a provision, and the dates the rule states.

Reconciliation step 5 is a person's act. ``reconcile.propose_links`` lists the
final rules that *might* explain a change; a reviewer reads the rule (see
``link-packet``) and decides. This module is how that decision is written
down, and it decides nothing itself:

* :func:`propose_amends` records the claim "document D amends provision P"
  with an exact quote from D - normally the amendatory instruction that names
  P - held in the raw store and addressed by character offsets;
* :func:`propose_date` records "document D states this effective (or
  compliance) date" for named provisions or for the whole document, with the
  passage the person read the date from. The date is the person's reading;
  no code here reads a date out of the passage.

Both create a ``candidate`` under the person's name. A candidate is nothing
until a second person reviews it and an approver approves it; the creator can
do neither. Both check by default and write only with ``commit``.

Warnings are for the person and never block: a quoted passage that does not
contain the section number, later staged documents on the same docket. An
empty list of warnings is not a finding that the link is right.
"""
from __future__ import annotations

import re

from . import ids, reconcile
from .ingest import fr_text
from .review.packet import concerns
from .review.workflow import ReviewError

METHOD = "manual_curation:amendment_link"
DATE_PREDICATES = {"effective": "HAS_EFFECTIVE_DATE", "compliance": "HAS_COMPLIANCE_DATE"}
STANDING_NOTE = ("A candidate link is one person's reading and is not confirmed until it is reviewed and approved by "
                 "others. A change with no approved link has an unknown cause, not no cause; a rule with no approved "
                 "date has an unknown date.")


class LinkError(ValueError):
    pass


def _record(text_records, document_number: str) -> dict:
    """The held text record of one document, from the output of ``fetch-fr-text``."""
    found = [r for r in text_records if r.get("document_number") == document_number]
    if not found:
        raise LinkError(f"no text record for document {document_number}; run fetch-fr-text for it first")
    record = found[-1]
    if not record.get("artifact_sha256"):
        raise LinkError(f"the text of document {document_number} is not held ({record.get('status')})")
    return record


def _provision(store, provision_id: str) -> dict:
    row = store.con.execute("SELECT * FROM provisions WHERE id=?", (provision_id,)).fetchone()
    if not row:
        raise LinkError(f"unknown provision {provision_id}; only a provision observed in an ingested snapshot can be linked")
    return dict(row)


def _part_of(provision: dict) -> str:
    return provision["parent_id"] or provision["id"]


def _evidence(record: dict, span, quote_text: str, role: str) -> dict:
    start, end = span
    return {"role": role, "source_id": record.get("source_id"), "document_number": record["document_number"],
            "document_class": record.get("document_class"), "artifact_sha256": record["artifact_sha256"],
            "text_sha256": record.get("text_sha256"), "start": start, "end": end, "quote": quote_text}


def _quote(raw, record: dict, span) -> str:
    try:
        text = fr_text.text_of(raw, record)
    except KeyError:
        raise LinkError(f"the raw store does not hold artifact {record['artifact_sha256']}") from None
    start, end = span
    if not (isinstance(start, int) and isinstance(end, int)) or not 0 <= start < end <= len(text):
        raise LinkError(f"offsets {start}-{end} are outside the document text ({len(text)} characters)")
    return text[start:end]


def _action(raw, record: dict):
    """The document's own ACTION line, read from the held page. None when the page prints none."""
    try:
        return fr_text.header(fr_text.text_of(raw, record))["action_as_printed"]
    except KeyError:
        raise LinkError(f"the raw store does not hold artifact {record['artifact_sha256']}") from None


def _action_warnings(action) -> list:
    # the staged class comes from the API's "type"; documents typed "Rule" include guidance and notification
    # announcements. What kind of act the document is stays a reviewer's judgement: this only points at the line.
    if action is None:
        return ["no ACTION line was found in the document; check what kind of document it is"]
    if "final rule" not in action.lower():
        return [f"the document's ACTION line reads {action!r}, not a final rule by its own description; "
                "check that it can amend the CFR or state a date for it"]
    return []


def _follow_up_warnings(documents, document_number: str) -> list:
    if documents is None:
        return ["no staged documents were given, so later documents on the same docket were not looked for"]
    for rule in reconcile.follow_ups(list(documents)):
        if rule["document_number"] == document_number and rule["later_documents"]:
            numbers = ", ".join(d["document_number"] for d in rule["later_documents"])
            return [f"later staged documents: {numbers}. " + reconcile.FOLLOW_UP_WARNING]
    return []


def _result(workflow, aid, *, commit, claim, quote_text, warnings) -> dict:
    exists = bool(workflow.con.execute("SELECT 1 FROM assertions WHERE id=?", (aid,)).fetchone())
    return {"assertion_id": aid, "committed": bool(commit), "already_recorded": exists and not commit,
            "status": workflow.status(aid) if exists else None, "claim": claim, "quote": quote_text,
            "warnings": warnings, "note": STANDING_NOTE}


def propose_amends(workflow, raw, *, text_records, document_number: str, provision_id: str, span, created_by: str,
                   role: str = "amendatory_instruction", change_events=(), resulting_version_id: str = None,
                   documents=None, commit: bool = False) -> dict:
    """Check, and with ``commit`` record, a candidate "document amends provision" claim. Returns a report.

    ``span`` is (start, end) into the document's text, as the link packet
    prints it. ``change_events`` name the rows of the source's change log the
    person says this rule explains, each by its key ("chg_...") or by its row
    number in this store; the claim keeps the keys, which mean the same in
    every store. ``resulting_version_id`` names the text
    they say resulted. With a resulting version the claim's source status is
    'codified', otherwise 'final_rule_not_yet_codified'. Neither is inferred.
    """
    store = workflow.store
    record = _record(text_records, document_number)
    provision = _provision(store, provision_id)
    part_id = _part_of(provision)
    events = []
    for reference in change_events or ():
        try:
            row = reconcile.find_event(store, reference)
        except KeyError:
            raise LinkError(f"unknown change event {reference}") from None
        if row["part_id"] != part_id or (provision["parent_id"] and row["provision_id"] != provision_id):
            raise LinkError(f"change event {reference} is about {row['provision_id'] or row['part_id']}, not {provision_id}")
        events.append(row)
    events = sorted({e["key"]: e for e in events}.values(), key=lambda e: e["key"])
    if resulting_version_id:
        try:
            version = store.get_version(resulting_version_id)
        except KeyError:
            raise LinkError(f"unknown provision version {resulting_version_id}") from None
        if version["provision_id"] != provision_id:
            raise LinkError(f"{resulting_version_id} is not a version of {provision_id}")
    quote_text = _quote(raw, record, span)
    scope = {"document_number": document_number, "publication_date": record.get("publication_date"),
             "action_as_printed": _action(raw, record), "change_event_keys": [e["key"] for e in events],
             "amendment_dates_in_source_log": sorted({e["amendment_date"] for e in events}),
             "resulting_version_id": resulting_version_id}
    claim = {"subject": ids.fr_document_id(document_number), "predicate": "AMENDS", "object": provision_id,
             "scope": scope, "source_legal_status": "codified" if resulting_version_id else "final_rule_not_yet_codified"}
    try:
        aid = workflow.propose(**claim, created_by=created_by, method=METHOD, check_only=not commit,
                               document_evidence=[_evidence(record, span, quote_text, role)])
    except ReviewError as exc:
        raise LinkError(str(exc)) from None
    warnings = _action_warnings(scope["action_as_printed"])
    number = provision["section"] or provision["part"]
    if not re.search(r"(?<![\d.])" + re.escape(str(number)) + r"(?![\d])", quote_text):
        warnings.append(f"the quoted passage does not contain {number!r}; check that it is the passage about {provision_id}")
    if not events:
        warnings.append("no change event is named, so the link is not tied to a change the source's log shows")
    warnings += _follow_up_warnings(documents, document_number)
    return _result(workflow, aid, commit=commit, claim=claim, quote_text=quote_text, warnings=warnings)


def propose_date(workflow, raw, *, text_records, document_number: str, kind: str, date: str, span, created_by: str,
                 provision_ids=(), whole_document: bool = False, role: str = "dates_statement", documents=None,
                 commit: bool = False) -> dict:
    """Check, and with ``commit`` record, a candidate "document states this date" claim. Returns a report.

    ``date`` is what the person read (YYYY-MM-DD). It is stored as given and is
    never derived from the quoted passage. The claim covers the provisions in
    ``provision_ids``, or the whole document when ``whole_document`` is set;
    one of the two must be chosen, because a rule can give different dates to
    different provisions.
    """
    if kind not in DATE_PREDICATES:
        raise LinkError(f"date kind {kind!r} is not one of {', '.join(sorted(DATE_PREDICATES))}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        raise LinkError(f"date {date!r} is not YYYY-MM-DD")
    try:
        import datetime
        datetime.date.fromisoformat(date)
    except ValueError:
        raise LinkError(f"date {date!r} is not a calendar date") from None
    provision_ids = sorted(set(provision_ids or ()))
    if bool(provision_ids) == bool(whole_document):
        raise LinkError("say what the date covers: either the provisions it applies to or the whole document, not both")
    for provision_id in provision_ids:
        _provision(workflow.store, provision_id)
    record = _record(text_records, document_number)
    quote_text = _quote(raw, record, span)
    scope = {"document_number": document_number, "publication_date": record.get("publication_date"),
             "action_as_printed": _action(raw, record),
             "applies_to": provision_ids if provision_ids else "whole_document"}
    claim = {"subject": ids.fr_document_id(document_number), "predicate": DATE_PREDICATES[kind], "object": date,
             "scope": scope, "source_legal_status": "final_rule_not_yet_codified"}
    try:
        aid = workflow.propose(**claim, created_by=created_by, method=METHOD, check_only=not commit,
                               document_evidence=[_evidence(record, span, quote_text, role)])
    except ReviewError as exc:
        raise LinkError(str(exc)) from None
    warnings = _action_warnings(scope["action_as_printed"])
    if date[:4] not in quote_text:
        warnings.append(f"the quoted passage does not contain the year {date[:4]}; check that the date was read from it")
    warnings += _follow_up_warnings(documents, document_number)
    return _result(workflow, aid, commit=commit, claim=claim, quote_text=quote_text, warnings=warnings)


def status(store, workflow, part_id: str) -> dict:
    """Where the links of one part stand: per change date, the recorded AMENDS claims by review status.

    Holds offsets and hashes but no text. Only ``approved`` claims are
    confirmed; the rest are listed so a reviewer can see what is waiting.
    """
    rows = [workflow.get(r[0]) for r in store.con.execute(
        "SELECT id FROM assertions WHERE predicate IN ('AMENDS','HAS_EFFECTIVE_DATE','HAS_COMPLIANCE_DATE') ORDER BY id")]
    links = [r for r in rows if r["predicate"] == "AMENDS" and concerns(r, part_id)]
    documents = {r["scope"].get("document_number") for r in links}
    dates = [r for r in rows if r["predicate"] != "AMENDS" and r["scope"].get("document_number") in documents]

    def brief(item):
        return {"assertion_id": item["id"], "status": item["status"], "document_number": item["scope"].get("document_number"),
                "predicate": item["predicate"], "object": item["object"], "created_by": item["created_by"],
                "source_legal_status": item["source_legal_status"],
                **({"applies_to": item["scope"].get("applies_to")} if item["predicate"] != "AMENDS" else
                   {"resulting_version_id": item["scope"].get("resulting_version_id")}),
                "evidence": [{"role": e["role"], "artifact_sha256": e["artifact_sha256"], "start": e["span_start"],
                              "end": e["span_end"]} for e in item["document_evidence"]]}
    by_event = {}
    for item in links:
        for key in item["scope"].get("change_event_keys") or []:
            by_event.setdefault(key, []).append(item)
    events = reconcile.change_events(store, part_id)
    log_start = min((e["amendment_date"] for e in events), default=None)
    changes = []
    for day in sorted({e["amendment_date"] for e in events}):
        own = [e for e in events if e["amendment_date"] == day]
        claims = {i["id"]: i for e in own for i in by_event.get(e["key"], [])}
        approved = sorted(i["scope"]["document_number"] for i in claims.values() if i["status"] == "approved")
        changes.append({"amendment_date": day, "change_events": len(own), "is_log_start": day == log_start,
                        "events_with_an_approved_link": sum(
                            any(i["status"] == "approved" for i in by_event.get(e["key"], [])) for e in own),
                        "approved_links_from": sorted(set(approved)),
                        "claims_awaiting_a_decision": sum(i["status"] in ("candidate", "reviewed", "disputed")
                                                          for i in claims.values())})
    tally = lambda items: {s: sum(i["status"] == s for i in items) for s in sorted({i["status"] for i in items})}
    return {"part_id": part_id, "note": STANDING_NOTE, "links": tally(links), "dates": tally(dates),
            "changes": changes, "link_claims": [brief(i) for i in links], "date_claims": [brief(i) for i in dates]}


AS_OF_NOTE = ("Only approved claims are listed. None listed means none has been approved, not that no rule amended the "
              "provision or that no date applies. A stated date is a person's reading of the quoted passage, approved "
              "by another; it is not derived from the snapshots, and the snapshot dates are not effective dates.")


def confirmed(store, workflow, provision_id: str) -> list:
    """Approved AMENDS claims on a provision or on its part, each with the approved dates of the same document.

    A date is listed with a link when it names the provision (or the part) or
    covers the whole document. An approved date for a document with no approved
    link to this provision is not listed here: nothing approved ties it to it.
    """
    row = store.con.execute("SELECT parent_id FROM provisions WHERE id=?", (provision_id,)).fetchone()
    targets = {provision_id} | ({row["parent_id"]} if row and row["parent_id"] else set())
    approved = workflow.approved()
    out = []
    for item in approved:
        if item["predicate"] != "AMENDS" or item["object"] not in targets:
            continue
        number = item["scope"].get("document_number")
        dates = {"HAS_EFFECTIVE_DATE": [], "HAS_COMPLIANCE_DATE": []}
        for other in approved:
            if other["predicate"] not in dates or other["scope"].get("document_number") != number:
                continue
            applies = other["scope"].get("applies_to")
            if applies == "whole_document" or (isinstance(applies, list) and targets & set(applies)):
                dates[other["predicate"]].append({
                    "date": other["object"], "assertion_id": other["id"],
                    "covers": "whole_document" if applies == "whole_document" else sorted(targets & set(applies))})
        out.append({"assertion_id": item["id"], "document_number": number, "amends": item["object"],
                    "publication_date": item["scope"].get("publication_date"),
                    "action_as_printed": item["scope"].get("action_as_printed"),
                    "resulting_version_id": item["scope"].get("resulting_version_id"),
                    "amendment_dates_in_source_log": item["scope"].get("amendment_dates_in_source_log") or [],
                    "source_legal_status": item["source_legal_status"],
                    "effective_dates": sorted(dates["HAS_EFFECTIVE_DATE"], key=lambda d: (d["date"], d["assertion_id"])),
                    "compliance_dates": sorted(dates["HAS_COMPLIANCE_DATE"], key=lambda d: (d["date"], d["assertion_id"]))})
    return sorted(out, key=lambda l: (l["publication_date"] or "", l["document_number"] or "", l["assertion_id"]))


def as_of(store, workflow, provision_id: str, date: str) -> dict:
    """``store.as_of`` plus the approved links and dates for the provision. The observation itself is not altered.

    Two disagreements between an approved effective date and the snapshots are
    named as caveats, never resolved: the snapshot showing the resulting text
    before the stated date, and still showing other text on or after it.
    """
    result = store.as_of(provision_id, date)
    links_ = confirmed(store, workflow, provision_id)
    result["confirmed_amendments"] = {"note": AS_OF_NOTE, "links": links_}
    shown = result["version"]["id"] if result.get("version") else None
    for link in links_:
        resulting = link["resulting_version_id"]
        if not resulting or link["amends"] != provision_id or result["state"] == "unknown":
            continue
        for stated in link["effective_dates"]:
            if date < stated["date"] and shown == resulting:
                result["caveats"].append(
                    f"the text shown is what document {link['document_number']} is approved as having produced, and "
                    f"its approved effective date is {stated['date']}, after {date}: the source showed the text "
                    "before the stated effective date")
            elif date >= stated["date"] and shown != resulting:
                seen = store.con.execute(
                    "SELECT 1 FROM observations WHERE provision_id=? AND version_id=? AND snapshot_date<=?",
                    (provision_id, resulting, date)).fetchone()
                if not seen:
                    result["caveats"].append(
                        f"source conflict: document {link['document_number']} has an approved effective date of "
                        f"{stated['date']} and is approved as producing version {resulting}, but no snapshot up to "
                        f"{date} shows that text")
    return result

