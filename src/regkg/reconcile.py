"""Reconciliation steps 2 and 4 (docs/RECONCILIATION_DESIGN.md).

Step 2 stores the rows of a source's change log as *change events*. Step 4
lists, for each amendment date of a part, the staged Federal Register final
rules that might explain it. Step 7 lists, for each staged final rule, the
later staged documents that share its docket, its RIN or a correction
reference, so a rule that may have been corrected, delayed, stayed or withdrawn
carries a warning until someone has looked. Nothing here decides anything: a proposal with
exactly one candidate is still only a proposal, every record stays ``staged``,
and no date is promoted to a legal effective date.

A Federal Register document names CFR parts, not sections, so proposals are made
per (part, amendment date) and list the change events they cover.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import ids
from .storage.raw import utc_now

METHOD = "date_window_v2"       # v2: page-range pointer matching; later-document warnings on candidates
DEFAULT_TOLERANCE_DAYS = 7
OUTCOMES = ("log_start", "no_candidate", "one_candidate", "multiple_candidates")


class ReconcileError(ValueError):
    pass


def _iso(value, what: str) -> str:
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise ReconcileError(f"{what} is not an ISO date: {value!r}") from None
    return value


def _flag(value):
    return None if value is None else int(bool(value))


def record_change_events(store, rows, *, title, part, artifact_sha256: str, source_id: str,
                         recorded_at: str = None) -> dict:
    """Store change-log rows for one part. Idempotent; a malformed log is rejected whole."""
    part_id = ids.cfr_part_id(title, part)
    prepared = []
    for row in rows:
        if not isinstance(row, dict):
            raise ReconcileError("change-log row is not an object")
        if str(row.get("part")) != str(part):
            raise ReconcileError(f"change-log row is for part {row.get('part')!r}, expected {part!r}")
        identifier, unit_type = row.get("identifier"), row.get("type")
        if not identifier or not unit_type:
            raise ReconcileError("change-log row has no identifier or type")
        provision_id = None
        if unit_type == "section":
            try:
                provision_id = ids.cfr_section_id(title, identifier)
            except ids.IdentifierError:
                provision_id = None     # e.g. a reserved range "820.20-820.30": not one provision, kept as text
        elif unit_type == "appendix":
            try:
                provision_id = ids.cfr_appendix_id(title, part, identifier)
            except ids.IdentifierError:
                provision_id = None
        prepared.append((part_id, provision_id, unit_type, str(identifier), row.get("name"),
                         _iso(row.get("amendment_date"), "amendment_date"), _iso(row.get("issue_date"), "issue_date"),
                         _flag(row.get("substantive")), _flag(row.get("removed"))))
    now, new = recorded_at or utc_now(), 0
    cur = store.con.cursor()
    try:
        for rec in prepared:
            if cur.execute(
                    "SELECT 1 FROM change_events WHERE part_id=? AND provision_id IS ? AND unit_type=? AND identifier=? "
                    "AND name IS ? AND amendment_date=? AND issue_date=? AND substantive IS ? AND removed IS ? "
                    "AND source_id=?", rec + (source_id,)).fetchone():
                continue
            cur.execute(
                "INSERT INTO change_events (part_id, provision_id, unit_type, identifier, name, amendment_date, "
                "issue_date, substantive, removed, source_id, artifact_sha256, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                rec + (source_id, artifact_sha256, now))
            new += 1
        store.con.commit()
    except BaseException:
        store.con.rollback()
        raise
    return {"part_id": part_id, "rows": len(prepared), "new_events": new}


_KEY_FIELDS = ("part_id", "provision_id", "unit_type", "identifier", "name", "amendment_date", "issue_date",
               "substantive", "removed", "source_id")


def event_key(event) -> str:
    """A name for a change event that does not depend on the store it is in.

    A row number is local: a rebuilt store numbers its events afresh. The key is
    a hash of exactly the fields that make two log rows the same event (the ones
    ``record_change_events`` compares), so the same row of the source's log has
    the same key in every store.
    """
    return "chg_" + ids.sha256_hex(ids.canonical_json({k: event[k] for k in _KEY_FIELDS}).encode("utf-8"))[:20]


def change_events(store, part_id: str) -> list:
    rows = [dict(r) for r in store.con.execute(
        "SELECT * FROM change_events WHERE part_id=? ORDER BY amendment_date, issue_date, identifier, id", (part_id,))]
    for row in rows:
        row["key"] = event_key(row)
    return rows


def find_event(store, reference) -> dict:
    """One change event by its key ("chg_...") or, within this store only, by its row number. KeyError if absent."""
    reference = str(reference).strip()
    if reference.startswith("chg_"):
        found = [dict(r) for r in store.con.execute("SELECT * FROM change_events ORDER BY id")
                 if event_key(r) == reference]
    elif reference.isdigit():
        found = [dict(r) for r in store.con.execute("SELECT * FROM change_events WHERE id=?", (int(reference),))]
    else:
        found = []
    if not found:
        raise KeyError(reference)
    return {**found[0], "key": event_key(found[0])}


def amendment_dates(store, part_id: str) -> list:
    return [r[0] for r in store.con.execute(
        "SELECT DISTINCT amendment_date FROM change_events WHERE part_id=? ORDER BY 1", (part_id,))]


def _names_part(document: dict, title, part) -> bool:
    for ref in (document.get("source") or {}).get("cfr_references") or []:
        if isinstance(ref, dict) and str(ref.get("title")) == str(int(title)) and str(ref.get("part")) == str(part):
            return True
    return False


def _delta(day, amendment: date):
    try:
        return (date.fromisoformat(day) - amendment).days if isinstance(day, str) else None
    except ValueError:
        return None


_FR_CITE = re.compile(r"\b(\d+)\s+FR\s+(\d+)\b")


def amendment_links(store, part_id: str, snapshot_dates) -> list:
    """Pending-amendment pointers the source showed on the part or its sections at the given dates."""
    marks = ",".join("?" * len(snapshot_dates))
    rows = store.con.execute(
        f"SELECT DISTINCT l.provision_id, l.snapshot_date, l.text, l.ref FROM amendment_links l "
        f"JOIN provisions p ON p.id = l.provision_id WHERE (p.id=? OR p.parent_id=?) AND l.snapshot_date IN ({marks}) "
        "ORDER BY l.snapshot_date, l.provision_id, l.text", (part_id, part_id, *snapshot_dates))
    return [{"provision_id": r[0], "snapshot_date": r[1], "text": r[2], "ref": json.loads(r[3])} for r in rows]


def _link_points_to(link: dict, document: dict) -> bool:
    """True when a source pointer plausibly cites the document: same Federal Register
    volume, a page inside the document's page range (at or after its first page when
    no last page was staged), and (when the pointer carries a date) the document's
    publication date. Several documents can match."""
    cited = _FR_CITE.search(link["text"])
    source = document.get("source") or {}
    own = _FR_CITE.search(source.get("citation") or "")
    if not cited or not own or cited.group(1) != own.group(1) or int(cited.group(2)) < int(own.group(2)):
        return False
    last_page = source.get("end_page")
    if isinstance(last_page, int) and not isinstance(last_page, bool) and int(cited.group(2)) > last_page:
        return False                                    # the staged page range excludes the cited page
    stamp = link["ref"].get("ID", "")
    if re.fullmatch(r"\d{8}", stamp):
        return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}" == document.get("publication_date")
    return True


ACTION_KEYWORDS = (
    ("correction", re.compile(r"\bcorrect(?:ion|ing|ed)\b", re.I)),
    ("delay", re.compile(r"\b(?:delay(?:ed|s|ing)?|postpone[ds]?|extension of (?:the )?(?:effective|compliance) date)\b", re.I)),
    ("stay", re.compile(r"\bstay(?:ed|s)?\b", re.I)),
    ("withdrawal", re.compile(r"\bwithdraw(?:al|n|s|ing)?\b", re.I)),
)
FOLLOW_UP_WARNING = ("A later staged document shares this rule's docket, RIN or a correction reference. It may correct, "
                     "delay, stay or withdraw the rule. Unreviewed: read it before relying on any date above.")


def _identifiers(document: dict) -> dict:
    source = document.get("source") or {}
    def clean(values):
        return sorted({" ".join(str(v).split()) for v in values or [] if isinstance(v, str) and v.strip()})
    return {"docket_ids": clean(source.get("docket_ids")), "regulation_id_numbers": clean(source.get("regulation_id_numbers"))}


def _correction_refs(document: dict) -> set:
    """Document numbers the source's own correction fields point to, in either direction."""
    source, found = document.get("source") or {}, set()
    for value in [source.get("correction_of")] + list(source.get("corrections") or []):
        if isinstance(value, str):
            match = re.search(r"(\d{4}-\d{4,6}|[A-Z]\d-\d{4,6})(?:\.json)?/?$", value.strip())
            found.add(match.group(1) if match else value.strip())
    return found


def action_keywords(document: dict) -> list:
    """Which of correction / delay / stay / withdrawal the document's action line and title mention.

    A keyword match on the publisher's own wording. It is a prompt for a reader,
    not a classification: "stay" in a title can mean something else entirely.
    """
    source = document.get("source") or {}
    text = f"{source.get('action') or ''} {source.get('title') or ''}"
    return [name for name, pattern in ACTION_KEYWORDS if pattern.search(text)]


def follow_ups(documents, *, title=None, part=None) -> list:
    """For each staged final rule, the later staged documents tied to it by docket, RIN or a correction reference.

    Only documents in ``documents`` can be found, so a follow-up that was not
    staged (another document type, or not listed under the same CFR part) is
    missed: an empty list is not evidence that a rule stands unmodified. With
    ``title`` and ``part``, only rules naming that part are listed; their
    follow-ups may name any part. Nothing is linked: every entry is ``staged``.
    """
    documents = sorted(documents, key=lambda d: (d.get("publication_date") or "", d["document_number"]))
    out = []
    for rule in documents:
        if rule.get("document_class") != "final_rule" or rule.get("is_proposed"):
            continue
        if part is not None and not _names_part(rule, title, part):
            continue
        own, own_refs, later = _identifiers(rule), _correction_refs(rule), []
        for other in documents:
            if other["document_number"] == rule["document_number"]:
                continue
            if not rule.get("publication_date") or not other.get("publication_date") \
                    or other["publication_date"] <= rule["publication_date"]:
                continue
            theirs = _identifiers(other)
            shared = {key: sorted(set(own[key]) & set(theirs[key])) for key in own}
            by_reference = rule["document_number"] in _correction_refs(other) or other["document_number"] in own_refs
            if not (shared["docket_ids"] or shared["regulation_id_numbers"] or by_reference):
                continue
            source = other.get("source") or {}
            later.append({"document_number": other["document_number"], "document_class": other.get("document_class"),
                          "publication_date": other["publication_date"], "citation": source.get("citation"),
                          "action": source.get("action"), "action_keywords": action_keywords(other),
                          "effective_on_as_published": other.get("effective_on_as_published"),
                          "shared_docket_ids": shared["docket_ids"],
                          "shared_regulation_id_numbers": shared["regulation_id_numbers"],
                          "named_in_correction_fields": by_reference,
                          "raw_artifact_sha256": other.get("raw_artifact_sha256")})
        out.append({"document_number": rule["document_number"], "publication_date": rule.get("publication_date"),
                    "citation": (rule.get("source") or {}).get("citation"),
                    "action": (rule.get("source") or {}).get("action"),
                    "later_documents": later, "warning": FOLLOW_UP_WARNING if later else None,
                    "review_status": "staged"})
    return out


def proposed_rules(documents, *, title, part) -> list:
    """Staged proposed rules that name the part. Listed so a reader knows they exist; a proposal is not law."""
    out = []
    for doc in sorted(documents, key=lambda d: (d.get("publication_date") or "", d["document_number"])):
        if doc.get("is_proposed") and _names_part(doc, title, part):
            source = doc.get("source") or {}
            out.append({"document_number": doc["document_number"], "publication_date": doc.get("publication_date"),
                        "citation": source.get("citation"), "action": source.get("action"),
                        "comments_close_on": source.get("comments_close_on"), **_identifiers(doc),
                        "treat_as_effective_law": False, "review_status": "staged"})
    return out


def _outcome(count: int) -> str:
    return ("no_candidate", "one_candidate")[count] if count < 2 else "multiple_candidates"


def propose_links(store, documents, *, title, part, tolerance_days: int = DEFAULT_TOLERANCE_DAYS,
                  recorded_at: str = None) -> list:
    """Propose, per amendment date, the staged final rules that might explain the change.

    ``documents`` are staged Federal Register records (see regkg.ingest.federal_register).
    Only final rules that name the part are considered; a proposed rule is never a
    candidate. A document is a candidate when its published effective date, or
    its publication date, is within ``tolerance_days`` of the amendment date, or
    when the source itself showed a pending-amendment pointer citing it on the
    amendment date or the day before; the basis is recorded for each. ``outcome_effective`` counts only candidates that
    match on the published effective date (the rule in the design);
    ``outcome_any`` counts both bases. The earliest date in a change log is where
    the source's history begins, not a change, and is reported as ``log_start``.
    """
    if tolerance_days < 0:
        raise ReconcileError("tolerance_days must not be negative")
    part_id = ids.cfr_part_id(title, part)
    events = change_events(store, part_id)
    if not events:
        return []
    rules = sorted((d for d in documents if d.get("document_class") == "final_rule"
                    and not d.get("is_proposed") and _names_part(d, title, part)),
                   key=lambda d: d["document_number"])
    dates = sorted({e["amendment_date"] for e in events})
    later = {f["document_number"]: f for f in follow_ups(documents, title=title, part=part)}
    now, out = recorded_at or utc_now(), []
    for day in dates:
        amendment = date.fromisoformat(day)
        candidates = []
        links = amendment_links(store, part_id, [(amendment - timedelta(days=1)).isoformat(), day])
        for doc in rules if day != dates[0] else []:
            eff = _delta(doc.get("effective_on_as_published"), amendment)
            pub = _delta(doc.get("publication_date"), amendment)
            basis = [name for name, delta in (("effective_on", eff), ("publication_date", pub))
                     if delta is not None and abs(delta) <= tolerance_days]
            cited_by = sorted({link["text"] for link in links if _link_points_to(link, doc)})
            if cited_by:
                basis.append("source_amendment_link")
            if basis:
                candidates.append({
                    "source_amendment_links": cited_by, "citation": (doc.get("source") or {}).get("citation"),
                    "document_number": doc["document_number"], "basis": basis,
                    "publication_date": doc.get("publication_date"), "publication_delta_days": pub,
                    "effective_on_as_published": doc.get("effective_on_as_published"), "effective_delta_days": eff,
                    "action": (doc.get("source") or {}).get("action"),
                    "raw_artifact_sha256": doc.get("raw_artifact_sha256"),
                    "pages": [(doc.get("source") or {}).get("start_page"), (doc.get("source") or {}).get("end_page")],
                    "later_documents": [d["document_number"] for d in later[doc["document_number"]]["later_documents"]],
                    "warning": later[doc["document_number"]]["warning"],
                    "treat_as_effective_law": False})
        if day == dates[0]:
            outcome_effective = outcome_any = "log_start"
        else:
            outcome_effective = _outcome(sum("effective_on" in c["basis"] for c in candidates))
            outcome_any = _outcome(len(candidates))
        record = {"part_id": part_id, "amendment_date": day,
                  "change_event_ids": [e["id"] for e in events if e["amendment_date"] == day],
                  "method": METHOD, "tolerance_days": tolerance_days, "candidates": candidates,
                  "outcome_effective": outcome_effective, "outcome_any": outcome_any,
                  "documents_considered": len(rules), "review_status": "staged"}
        stored = (part_id, day, json.dumps(record["change_event_ids"]), METHOD, tolerance_days,
                  json.dumps(candidates, sort_keys=True), outcome_effective, outcome_any, len(rules))
        if not store.con.execute(
                "SELECT 1 FROM link_proposals WHERE part_id=? AND amendment_date=? AND change_event_ids=? AND method=? "
                "AND tolerance_days=? AND candidates=? AND outcome_effective=? AND outcome_any=? "
                "AND documents_considered=?", stored).fetchone():
            store.con.execute(
                "INSERT INTO link_proposals (part_id, amendment_date, change_event_ids, method, tolerance_days, "
                "candidates, outcome_effective, outcome_any, documents_considered, recorded_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)", stored + (now,))
        out.append(record)
    store.con.commit()
    return out


def compare_log_with_text(store, part_id: str) -> list:
    """For each amendment date, compare the sections the change log names with the
    sections whose ingested text actually differs between the day before and that date.

    A date is ``not_comparable`` when either snapshot is missing. A logged section
    whose text is unchanged but whose pending-amendment pointer appeared or
    disappeared is listed separately: the source logs that editorial change too. So is
    a logged section whose text is unchanged but whose source notes differ. Agreement here
    says the corpus shows every change the log reports; it says nothing about why
    the text changed or when the change took legal effect.
    """
    have = {r[0] for r in store.con.execute(
        "SELECT DISTINCT snapshot_date FROM snapshot_coverage WHERE part_id=?", (part_id,))}
    out = []
    for day in amendment_dates(store, part_id):
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        events = [e for e in change_events(store, part_id) if e["amendment_date"] == day]
        logged = {e["provision_id"] for e in events if e["provision_id"]}
        entry = {"amendment_date": day, "log_rows": len(events),
                 "log_rows_without_a_single_section": sorted(e["identifier"] for e in events if not e["provision_id"])}
        if not {before, day} <= have:
            out.append({**entry, "status": "not_comparable", "reason": "a snapshot for the date or the day before is missing"})
            continue
        diff = store.diff(before, day, part_id)
        observed = {x["provision_id"] for kind in ("added", "removed", "changed") for x in diff[kind]}

        def pointers(snapshot):
            return {(l["provision_id"], l["text"]) for l in amendment_links(store, part_id, [snapshot])}
        # sections where only the source's pending-amendment pointer appeared or disappeared
        pointer_only = {pid for pid, _text in pointers(before) ^ pointers(day)} & (logged - observed)
        # sections whose text is the same but whose source notes (citation, effective-date note, ...) differ
        note_only = {pid for pid in logged - observed - pointer_only
                     if store.notes_at(pid, before) != store.notes_at(pid, day)}
        unexplained = logged - observed - pointer_only - note_only
        out.append({**entry, "status": "agrees" if not unexplained and observed <= logged and not diff["unknown"] else "differs",
                    "added": len(diff["added"]), "removed": len(diff["removed"]), "changed": len(diff["changed"]),
                    "in_log_with_only_a_pointer_change": sorted(pointer_only),
                    "in_log_with_only_a_note_change": sorted(note_only),
                    "in_log_but_text_unchanged": sorted(unexplained),
                    "text_changed_but_not_in_log": sorted(observed - logged),
                    "unknown": len(diff["unknown"])})
    return out


def summarize(proposals: list) -> dict:
    """Counts for a report. 'changes' excludes the start of the source's log."""
    changes = [p for p in proposals if p["outcome_any"] != "log_start"]
    def tally(key):
        return {o: sum(p[key] == o for p in changes) for o in OUTCOMES[1:]}
    return {"amendment_dates": len(proposals), "changes": len(changes),
            "change_events": sum(len(p["change_event_ids"]) for p in changes),
            "by_effective_date": tally("outcome_effective"), "by_effective_or_publication_date": tally("outcome_any"),
            "note": "Proposals only. Nothing is selected, and no date here is a reviewed legal effective date."}
