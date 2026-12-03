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
                   role: str = "amendatory_instruction", change_event_ids=(), resulting_version_id: str = None,
                   documents=None, commit: bool = False) -> dict:
    """Check, and with ``commit`` record, a candidate "document amends provision" claim. Returns a report.

    ``span`` is (start, end) into the document's text, as the link packet
    prints it. ``change_event_ids`` name the rows of the source's change log
    the person says this rule explains; ``resulting_version_id`` names the text
    they say resulted. With a resulting version the claim's source status is
    'codified', otherwise 'final_rule_not_yet_codified'. Neither is inferred.
    """
    store = workflow.store
    record = _record(text_records, document_number)
    provision = _provision(store, provision_id)
    part_id = _part_of(provision)
    events = []
    for event_id in sorted(set(change_event_ids or ())):
        row = store.con.execute("SELECT * FROM change_events WHERE id=?", (event_id,)).fetchone()
        if not row:
            raise LinkError(f"unknown change event {event_id}")
        if row["part_id"] != part_id or (provision["parent_id"] and row["provision_id"] != provision_id):
            raise LinkError(f"change event {event_id} is about {row['provision_id'] or row['part_id']}, not {provision_id}")
        events.append(dict(row))
    if resulting_version_id:
        try:
            version = store.get_version(resulting_version_id)
        except KeyError:
            raise LinkError(f"unknown provision version {resulting_version_id}") from None
        if version["provision_id"] != provision_id:
            raise LinkError(f"{resulting_version_id} is not a version of {provision_id}")
    quote_text = _quote(raw, record, span)
    scope = {"document_number": document_number, "publication_date": record.get("publication_date"),
             "change_event_ids": [e["id"] for e in events],
             "amendment_dates_in_source_log": sorted({e["amendment_date"] for e in events}),
             "resulting_version_id": resulting_version_id}
    claim = {"subject": ids.fr_document_id(document_number), "predicate": "AMENDS", "object": provision_id,
             "scope": scope, "source_legal_status": "codified" if resulting_version_id else "final_rule_not_yet_codified"}
    try:
        aid = workflow.propose(**claim, created_by=created_by, method=METHOD, check_only=not commit,
                               document_evidence=[_evidence(record, span, quote_text, role)])
    except ReviewError as exc:
        raise LinkError(str(exc)) from None
    warnings = []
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
             "applies_to": provision_ids if provision_ids else "whole_document"}
    claim = {"subject": ids.fr_document_id(document_number), "predicate": DATE_PREDICATES[kind], "object": date,
             "scope": scope, "source_legal_status": "final_rule_not_yet_codified"}
    try:
        aid = workflow.propose(**claim, created_by=created_by, method=METHOD, check_only=not commit,
                               document_evidence=[_evidence(record, span, quote_text, role)])
    except ReviewError as exc:
        raise LinkError(str(exc)) from None
    warnings = []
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
        for event_id in item["scope"].get("change_event_ids") or []:
            by_event.setdefault(event_id, []).append(item)
    events = reconcile.change_events(store, part_id)
    log_start = min((e["amendment_date"] for e in events), default=None)
    changes = []
    for day in sorted({e["amendment_date"] for e in events}):
        own = [e for e in events if e["amendment_date"] == day]
        claims = {i["id"]: i for e in own for i in by_event.get(e["id"], [])}
        approved = sorted(i["scope"]["document_number"] for i in claims.values() if i["status"] == "approved")
        changes.append({"amendment_date": day, "change_events": len(own), "is_log_start": day == log_start,
                        "events_with_an_approved_link": sum(
                            any(i["status"] == "approved" for i in by_event.get(e["id"], [])) for e in own),
                        "approved_links_from": sorted(set(approved)),
                        "claims_awaiting_a_decision": sum(i["status"] in ("candidate", "reviewed", "disputed")
                                                          for i in claims.values())})
    tally = lambda items: {s: sum(i["status"] == s for i in items) for s in sorted({i["status"] for i in items})}
    return {"part_id": part_id, "note": STANDING_NOTE, "links": tally(links), "dates": tally(dates),
            "changes": changes, "link_claims": [brief(i) for i in links], "date_claims": [brief(i) for i in dates]}
