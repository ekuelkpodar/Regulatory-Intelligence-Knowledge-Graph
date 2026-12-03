"""Review worksheet: the queue as a table a reviewer fills in, and the import of what they decided.

``review-packet`` gives one command per decision, which does not scale to
hundreds of candidates. A worksheet is a CSV with one row per assertion and two
empty columns, ``decision`` and ``reason``. A person fills them in; ``apply``
records the decisions under that person's name.

The import is deliberately strict, because a file is easier to get wrong than a
command:

* nothing is written unless ``commit`` is set, and then all rows or none;
* an empty ``decision`` means "not looked at" and is skipped, never accepted;
* every row carries the hash of the quote it was made against, so a decision
  cannot land on an assertion other than the one the reviewer read;
* a row whose status has moved since the worksheet was written is refused;
* every rule of the review workflow still applies (roles, separation from the
  creator, a reason for a rejection, review before approval).

The worksheet quotes provision text, so it belongs under the working directory
and not in Git. This module never fills in a decision.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json

from .. import citations
from .packet import concerns
from .workflow import ReviewError

COLUMNS = ("assertion_id", "status", "provision", "paragraph", "predicate", "kind", "trigger", "quote",
           "observed_from", "observed_to", "on_current_text", "version_id", "quote_sha256", "decision", "reason")
DECISIONS = ("accept", "reject", "dispute")
# what "accept" means depends on who is deciding and where the assertion stands
ACCEPT = {("reviewer", "candidate"): "reviewed", ("approver", "reviewed"): "approved"}
OTHER = {"reject": "rejected", "dispute": "disputed"}


def quote_hash(quote) -> str:
    return hashlib.sha256((quote or "").encode("utf-8")).hexdigest()


def quoted(item: dict) -> str:
    """What the reviewer reads: the provision quote, or the passages quoted from the amending document."""
    if item.get("quote"):
        return item["quote"]
    return "\n[...]\n".join(row["quote"] for row in item.get("document_evidence") or [])


def _cell(text: str) -> str:
    # a spreadsheet would run a cell that starts with one of these as a formula
    return " " + text if text[:1] in ("=", "+", "-", "@") else text


def rows(store, workflow, *, part_id: str = None, statuses=("candidate", "reviewed")) -> list:
    """One row per assertion awaiting a decision, in reading order. ``decision`` and ``reason`` are empty."""
    latest = dict(store.con.execute("SELECT part_id, MAX(snapshot_date) FROM snapshot_coverage GROUP BY part_id").fetchall())
    out = []
    for item in workflow.queue(statuses=statuses):
        if part_id and not concerns(item, part_id):
            continue
        try:
            obj = json.loads(item["object"])
        except ValueError:
            obj = {}
        obj = obj if isinstance(obj, dict) else {}
        observed, parent = (None, None), None
        if item["provision_version_id"]:
            observed = store.con.execute("SELECT MIN(snapshot_date), MAX(snapshot_date) FROM observations WHERE version_id=?",
                                         (item["provision_version_id"],)).fetchone()
            parent = store.con.execute("SELECT parent_id FROM provisions WHERE id=?", (item["subject"],)).fetchone()
        current = bool(parent and observed[1] and observed[1] == latest.get(parent[0]))
        out.append({
            "assertion_id": item["id"], "status": item["status"], "provision": item["subject"],
            "paragraph": (item["scope"] or {}).get("paragraph") or "", "predicate": item["predicate"],
            "kind": obj.get("kind", ""), "trigger": obj.get("trigger", ""), "quote": _cell(quoted(item)),
            "observed_from": observed[0] or "", "observed_to": observed[1] or "",
            "on_current_text": "yes" if current else "no", "version_id": item["provision_version_id"] or "",
            "quote_sha256": quote_hash(quoted(item)), "decision": "", "reason": ""})
    out.sort(key=lambda r: (citations.section_key(r["provision"]), r["paragraph"], r["predicate"], r["assertion_id"]))
    return out


def to_csv(items: list) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(items)
    return buffer.getvalue()


def read(path) -> list:
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = {"assertion_id", "status", "quote_sha256", "decision", "reason"} - set(reader.fieldnames or [])
        if missing:
            raise ReviewError(f"not a review worksheet: missing column(s) {', '.join(sorted(missing))}")
        return [dict(row) for row in reader]


def plan(workflow, sheet: list, *, actor: str, role: str) -> dict:
    """Check every filled-in row. Writes nothing. ``problems`` empty means the sheet can be applied."""
    report = {"actor": actor, "role": role, "rows": len(sheet), "not_decided": 0, "decisions": [], "problems": []}
    if not (actor and actor.strip()):
        report["problems"].append({"row": None, "error": "a worksheet is applied under a person's name; none was given"})
    seen = set()
    for number, row in enumerate(sheet, start=2):                    # row 1 is the header
        decision = (row.get("decision") or "").strip().lower()
        reason = (row.get("reason") or "").strip() or None
        aid = (row.get("assertion_id") or "").strip()
        if not decision:
            report["not_decided"] += 1
            if reason:
                report["problems"].append({"row": number, "assertion_id": aid, "error": "a reason without a decision"})
            continue

        def refuse(message):
            report["problems"].append({"row": number, "assertion_id": aid, "error": message})
        if decision not in DECISIONS:
            refuse(f"decision {decision!r} is not one of {', '.join(DECISIONS)}")
            continue
        if aid in seen:
            refuse("the assertion appears more than once")
            continue
        seen.add(aid)
        try:
            assertion = workflow.get(aid)
        except KeyError:
            refuse("unknown assertion")
            continue
        if quote_hash(quoted(assertion)) != (row.get("quote_sha256") or "").strip():
            refuse("the quote this row was written for is not the assertion's quote")
            continue
        if assertion["status"] != (row.get("status") or "").strip():
            refuse(f"the assertion is now {assertion['status']}, not {row.get('status')!r} as when the worksheet was written")
            continue
        to_status = ACCEPT.get((role, assertion["status"])) if decision == "accept" else OTHER[decision]
        if to_status is None:
            refuse(f"a {role} cannot accept an assertion that is {assertion['status']}")
            continue
        try:
            workflow.check_transition(aid, to_status, actor=actor, role=role, reason=reason)
        except ReviewError as exc:
            refuse(str(exc))
            continue
        report["decisions"].append({"row": number, "assertion_id": aid, "from": assertion["status"], "to": to_status,
                                    "reason": reason})
    report["counts"] = {"to_record": len(report["decisions"]), "not_decided": report["not_decided"],
                        "problems": len(report["problems"]),
                        "by_outcome": {s: sum(d["to"] == s for d in report["decisions"])
                                       for s in sorted({d["to"] for d in report["decisions"]})}}
    return report


def apply(workflow, sheet: list, *, actor: str, role: str, commit: bool = False) -> dict:
    """Record the decisions in a filled-in worksheet: all of them, or none if any row is refused."""
    report = plan(workflow, sheet, actor=actor, role=role)
    report["committed"] = False
    if commit and not report["problems"] and report["decisions"]:
        workflow.transition_many([(d["assertion_id"], d["to"], d["reason"]) for d in report["decisions"]],
                                 actor=actor, role=role)
        report["committed"] = True
    return report
