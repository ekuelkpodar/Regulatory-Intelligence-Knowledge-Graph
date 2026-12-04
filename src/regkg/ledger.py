"""The review ledger: a backup of what people recorded, and a checked way to put it back.

Provisions, versions and change events can be rebuilt from the raw store.
Assertions, the evidence they quote and every review decision cannot: they are
human records, and a lost store would lose them. ``export`` writes them as one
JSON-lines file; ``restore`` puts them into a store that holds the same text.

A restore trusts nothing in the file that it can recompute:

* the file's digest and every assertion ID are recomputed;
* every quote is compared again with the provision version in the target
  store, and every document quote with the bytes in the raw store;
* every rule for creating a claim is applied again;
* each assertion's history must be a history the workflow could have
  produced: an allowed chain of transitions, the right roles, the creator
  never reviewing their own claim, review before approval, a reason where one
  is required, and approval only of a claim that could be approved.

It writes nothing unless ``commit`` is set, and then everything or nothing.
Where the store already holds an assertion, its content must be identical, and
one history must be the beginning of the other: the ledger's later decisions
are added, and a store that is ahead of an older ledger is left as it is. Where
the two histories disagree the ledger is refused. Nothing is ever overwritten.

The digest shows that a file is complete and unaltered since it was written.
It is not a signature: someone who can rewrite the file can rewrite the digest.
The ledger is as trustworthy as the place it is kept, like the store itself.
It contains provision text and Federal Register text and stays out of Git.
"""
from __future__ import annotations

import hashlib
import json

from . import ids
from .review import evidence as doc_evidence
from .review.workflow import (INDEPENDENT_OF_CREATOR, REASON_REQUIRED, ROLE_REQUIRED, TRANSITIONS, ReviewError,
                              ReviewWorkflow)

FORMAT, FORMAT_VERSION = "regkg-review-ledger", 1
ASSERTION_FIELDS = ("id", "subject", "predicate", "object", "scope", "jurisdiction", "provision_version_id",
                    "span_start", "span_end", "quote", "source_artifact_sha256", "source_legal_status", "valid_from",
                    "valid_to", "valid_to_open", "method", "confidence", "created_by", "supersedes", "recorded_at")
EVIDENCE_FIELDS = ("role", "source_id", "document_number", "document_class", "artifact_sha256", "text_method",
                   "text_sha256", "span_start", "span_end", "quote", "recorded_at")
EVENT_FIELDS = ("from_status", "to_status", "actor", "actor_role", "reason", "at")
NOTE = ("A backup of human records: assertions, the evidence they quote and their review history. Contains provision "
        "and Federal Register text. Not a source of law; an assertion is only what its last review event says it is.")


class LedgerError(ValueError):
    pass


def _line(record: dict) -> str:
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"


def _entries(store) -> list:
    """Every assertion with its evidence and history, a superseded assertion always before its successor."""
    rows = {r["id"]: dict(r) for r in store.con.execute("SELECT * FROM assertions")}
    ordered, placed = [], set()

    def place(aid, trail=()):
        if aid in placed or aid not in rows:
            return
        if aid in trail:
            raise LedgerError(f"assertions supersede each other in a circle at {aid}")
        if rows[aid]["supersedes"]:
            place(rows[aid]["supersedes"], trail + (aid,))
        placed.add(aid)
        ordered.append(aid)
    for aid in sorted(rows, key=lambda a: (rows[a]["recorded_at"], a)):
        place(aid)
    out = []
    for aid in ordered:
        entry = {k: rows[aid][k] for k in ASSERTION_FIELDS}
        entry["scope"] = json.loads(entry["scope"])
        entry["document_evidence"] = [{k: r[k] for k in EVIDENCE_FIELDS} for r in store.con.execute(
            "SELECT * FROM document_evidence WHERE assertion_id=? ORDER BY artifact_sha256, span_start, span_end", (aid,))]
        entry["review_events"] = [{k: r[k] for k in EVENT_FIELDS} for r in store.con.execute(
            "SELECT * FROM review_events WHERE assertion_id=? ORDER BY id", (aid,))]
        out.append({"record": "assertion", **entry})
    return out


def export(store) -> str:
    """The ledger of ``store`` as text. The same store always gives the same text."""
    entries = _entries(store)
    body = _line({"record": "header", "format": FORMAT, "format_version": FORMAT_VERSION, "note": NOTE})
    body += "".join(_line(e) for e in entries)
    end = {"record": "end", "assertions": len(entries),
           "review_events": sum(len(e["review_events"]) for e in entries),
           "document_evidence": sum(len(e["document_evidence"]) for e in entries),
           "sha256_of_the_lines_above": hashlib.sha256(body.encode("utf-8")).hexdigest()}
    return body + _line(end)


def _claim_id(entry: dict) -> str:
    evidence = sorted([r["artifact_sha256"], r["span_start"], r["span_end"], r["role"]] for r in entry["document_evidence"])
    return ids.assertion_id({**{k: entry[k] for k in ("subject", "predicate", "object", "scope", "jurisdiction",
                                                      "provision_version_id", "span_start", "span_end", "method",
                                                      "supersedes")}, "document_evidence": evidence})


def read(text: str) -> dict:
    """Parse a ledger and check what can be checked without a store: its shape, its digest, every assertion ID."""
    lines = text.splitlines(keepends=True)
    if len(lines) < 2:
        raise LedgerError("not a review ledger: it has no header and end line")
    try:
        records = [json.loads(line) for line in lines]
    except ValueError as exc:
        raise LedgerError(f"not a review ledger: {exc}") from None
    header, end, entries = records[0], records[-1], records[1:-1]
    if not isinstance(header, dict) or header.get("record") != "header" or header.get("format") != FORMAT:
        raise LedgerError("not a review ledger: the first line is not its header")
    if header.get("format_version") != FORMAT_VERSION:
        raise LedgerError(f"ledger format version {header.get('format_version')!r} is not understood")
    if not isinstance(end, dict) or end.get("record") != "end":
        raise LedgerError("the ledger has no end line; the file is cut short")
    digest = hashlib.sha256("".join(lines[:-1]).encode("utf-8")).hexdigest()
    if end.get("sha256_of_the_lines_above") != digest:
        raise LedgerError("the ledger's digest does not match its content; the file was altered or is incomplete")
    seen = set()
    for number, entry in enumerate(entries, start=2):
        if not isinstance(entry, dict) or entry.get("record") != "assertion":
            raise LedgerError(f"line {number} is not an assertion record")
        missing = [k for k in ASSERTION_FIELDS + ("document_evidence", "review_events") if k not in entry]
        if missing:
            raise LedgerError(f"line {number} lacks {', '.join(missing)}")
        if any(set(EVIDENCE_FIELDS) - set(r) for r in entry["document_evidence"]) \
                or any(set(EVENT_FIELDS) - set(e) for e in entry["review_events"]):
            raise LedgerError(f"line {number} has an incomplete evidence or review record")
        if entry["id"] in seen:
            raise LedgerError(f"{entry['id']} appears more than once")
        seen.add(entry["id"])
        if _claim_id(entry) != entry["id"]:
            raise LedgerError(f"line {number}: {entry['id']} is not the ID of the claim recorded there")
    counts = {"assertions": len(entries), "review_events": sum(len(e["review_events"]) for e in entries),
              "document_evidence": sum(len(e["document_evidence"]) for e in entries)}
    if any(end.get(k) != v for k, v in counts.items()):
        raise LedgerError("the ledger's counts do not match its content")
    return {"entries": entries, "counts": counts, "sha256": digest}


def _stored(entry: dict) -> tuple:
    """The assertion row as the store keeps it."""
    values = dict(entry)
    values["scope"] = json.dumps(entry["scope"], sort_keys=True)
    values["valid_to_open"] = int(bool(entry["valid_to_open"]))
    return tuple(values[k] for k in ASSERTION_FIELDS)


def _check_history(workflow, entry: dict) -> None:
    """Raise unless the recorded history is one the workflow could have produced for this assertion."""
    events = entry["review_events"]
    if not events:
        raise ReviewError("it has no review history, not even its creation")
    first = events[0]
    if first["from_status"] is not None or first["to_status"] not in TRANSITIONS[None]:
        raise ReviewError("its history does not start with its creation in a pre-review state")
    if first["actor"] != entry["created_by"]:
        raise ReviewError("it was not created by the person its first event names")
    current = first["to_status"]
    for event in events[1:]:
        to = event["to_status"]
        if event["from_status"] != current:
            raise ReviewError(f"its history has a gap: an event starts from {event['from_status']} after {current}")
        if to not in TRANSITIONS.get(current, set()):
            raise ReviewError(f"transition {current} -> {to} is not allowed")
        if to in ROLE_REQUIRED and event["actor_role"] not in ROLE_REQUIRED[to]:
            raise ReviewError(f"role {event['actor_role']!r} may not move an assertion to {to}")
        if to in INDEPENDENT_OF_CREATOR and event["actor"] == entry["created_by"]:
            raise ReviewError("separation of duties: the creator of an assertion cannot review, approve or reject it")
        if to in REASON_REQUIRED and not (event["reason"] and event["reason"].strip()):
            raise ReviewError(f"a reason is required to mark an assertion {to}")
        if not (event["actor"] and event["actor"].strip()):
            raise ReviewError("a decision names nobody")
        if not event["at"]:
            raise ReviewError("a decision has no time")
        if to == "approved":
            if not any(e["to_status"] == "reviewed" for e in events[:events.index(event)]):
                raise ReviewError("an assertion must be reviewed before it is approved")
            workflow._check_publishable({**entry, "document_evidence": entry["document_evidence"]})
        current = to


def plan(store, raw, text: str) -> dict:
    """Check a ledger against a store. Writes nothing. ``problems`` empty means it can be restored."""
    parsed = read(text)
    workflow = ReviewWorkflow(store, raw)
    report = {"ledger_sha256": parsed["sha256"], "in_ledger": parsed["counts"], "problems": [], "to_add": [],
              "already_held": 0, "store_is_ahead": 0}
    coming = set()
    for entry in parsed["entries"]:
        aid = entry["id"]

        def refuse(message):
            report["problems"].append({"assertion_id": aid, "error": message})
        try:
            if entry["supersedes"] and entry["supersedes"] not in coming and not store.con.execute(
                    "SELECT 1 FROM assertions WHERE id=?", (entry["supersedes"],)).fetchone():
                raise ReviewError(f"it supersedes {entry['supersedes']}, which is in neither the ledger nor the store")
            span = None if entry["span_start"] is None else (entry["span_start"], entry["span_end"])
            workflow.propose(
                subject=entry["subject"], predicate=entry["predicate"], object=entry["object"],
                created_by=entry["created_by"], method=entry["method"], jurisdiction=entry["jurisdiction"],
                scope=entry["scope"], provision_version_id=entry["provision_version_id"], span=span,
                quote=entry["quote"], source_legal_status=entry["source_legal_status"], confidence=entry["confidence"],
                initial_status=(entry["review_events"] or [{}])[0].get("to_status", "candidate"), check_only=True,
                document_evidence=[doc_evidence.from_row(r) for r in entry["document_evidence"]] or None)
            for row in entry["document_evidence"]:
                checked = doc_evidence.verify(raw, doc_evidence.from_row(row))
                if any(checked[k] != row[k] for k in checked):
                    raise ReviewError("its document evidence is not what the raw store gives for that passage")
            _check_history(workflow, entry)
        except (ReviewError, doc_evidence.EvidenceError) as exc:
            refuse(str(exc))
            continue
        existing = store.con.execute("SELECT * FROM assertions WHERE id=?", (aid,)).fetchone()
        held = []
        if existing:
            if tuple(existing[k] for k in ASSERTION_FIELDS) != _stored(entry):
                refuse("the store holds this assertion with different content")
                continue
            held = [tuple(r[k] for k in EVENT_FIELDS) for r in store.con.execute(
                "SELECT * FROM review_events WHERE assertion_id=? ORDER BY id", (aid,))]
        wanted = [tuple(e[k] for k in EVENT_FIELDS) for e in entry["review_events"]]
        if len(held) > len(wanted) and held[:len(wanted)] == wanted:
            coming.add(aid)
            report["store_is_ahead"] += 1          # an older ledger: the store has every record in it and later ones
            continue
        if held != wanted[:len(held)]:
            refuse("the store records a history for this assertion that the ledger does not have; nothing is overwritten")
            continue
        coming.add(aid)
        if existing and len(held) == len(wanted):
            report["already_held"] += 1
            continue
        report["to_add"].append({"entry": entry, "new_assertion": not existing, "events": wanted[len(held):]})
    approved = {e["supersedes"] for e in parsed["entries"] if e["supersedes"] and e["id"] in coming
                and any(v["to_status"] == "approved" for v in e["review_events"])}
    approved |= {r[0] for r in store.con.execute(
        "SELECT a.supersedes FROM assertions a JOIN review_events e ON e.assertion_id = a.id "
        "WHERE a.supersedes IS NOT NULL AND e.to_status = 'approved'")}
    for entry in parsed["entries"]:
        if entry["id"] in coming and entry["id"] not in approved \
                and any(v["to_status"] == "superseded" for v in entry["review_events"]):
            report["problems"].append({"assertion_id": entry["id"], "error":
                                       "it is marked superseded, but no approved assertion names it as the one it replaces"})
            report["to_add"] = [a for a in report["to_add"] if a["entry"]["id"] != entry["id"]]
    report["counts"] = {"assertions_to_add": sum(a["new_assertion"] for a in report["to_add"]),
                        "review_events_to_add": sum(len(a["events"]) for a in report["to_add"]),
                        "already_held": report["already_held"], "store_is_ahead": report["store_is_ahead"],
                        "problems": len(report["problems"])}
    return report


def restore(store, raw, text: str, *, commit: bool = False) -> dict:
    """Put a ledger's records into ``store``: all of them, or none if any is refused. A check unless ``commit``."""
    report = plan(store, raw, text)
    additions = report.pop("to_add")
    report["committed"] = False
    if not commit or report["problems"] or not additions:
        return report
    try:
        for item in additions:
            entry = item["entry"]
            if item["new_assertion"]:
                store.con.execute(
                    f"INSERT INTO assertions ({', '.join(ASSERTION_FIELDS)}) VALUES ({','.join('?' * len(ASSERTION_FIELDS))})",
                    _stored(entry))
                store.con.executemany(
                    f"INSERT INTO document_evidence (assertion_id, {', '.join(EVIDENCE_FIELDS)}) "
                    f"VALUES (?,{','.join('?' * len(EVIDENCE_FIELDS))})",
                    [(entry["id"],) + tuple(r[k] for k in EVIDENCE_FIELDS) for r in entry["document_evidence"]])
            store.con.executemany(
                f"INSERT INTO review_events (assertion_id, {', '.join(EVENT_FIELDS)}) VALUES (?,?,?,?,?,?,?)",
                [(entry["id"],) + event for event in item["events"]])
        store.con.commit()
    except BaseException:
        store.con.rollback()
        raise
    report["committed"] = True
    return report
