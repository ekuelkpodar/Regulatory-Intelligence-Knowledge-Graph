"""Temporal impact: what changed between two dates, and which assertions rest on text that changed.

An impact report is a *draft for a reviewer*. It states what the ingested
snapshots show (sections added, removed, changed; which paragraphs differ) and
which assertions quote a version that is no longer shown. It does not say what
a change means, whether a duty changed, or when anything took legal effect.

Every assertion grounded in a replaced version is flagged for re-review, also
when its own paragraph reads the same in the new version: context in the same
section may have changed. The paragraph comparison is given so a reviewer can
prioritise, not so software can decide.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from . import reconcile

STATUS = "draft_requires_human_review"


def _paragraph_texts(version: dict) -> dict:
    out = {}
    for para in version["paragraphs"]:
        if para["id"]:
            out.setdefault(para["id"], version["text"][para["char_start"]:para["char_end"]])
    return out


def _assertions_on(workflow, version_id: str) -> list:
    rows = workflow.con.execute("SELECT id FROM assertions WHERE provision_version_id=? ORDER BY id", (version_id,))
    return [workflow.get(r[0]) for r in rows.fetchall()]


def restructured(store, workflow) -> dict:
    """Versions whose paragraph structure a later parser read differently, and the assertions on them.

    The text of such a version is unchanged, so every quote still matches. What
    can change is which paragraph a quote belongs to. An assertion is listed as
    ``unaffected`` only when its paragraph still exists with the same character
    span; otherwise it is listed for re-review with the reason. Nothing is
    altered: an assertion keeps its paragraph ID, its quote and its status.
    """
    report = {"status": STATUS, "versions": [], "assertions_to_re_review": [], "assertions_unaffected": 0,
              "note": ("Paragraph structure only; the text and version IDs are unchanged. An assertion listed here was "
                       "made against a structure that is no longer in force and needs a person to look at it again.")}
    rows = store.con.execute("SELECT DISTINCT version_id FROM version_structures ORDER BY version_id").fetchall()
    for (version_id,) in rows:
        history = store.structure_history(version_id)
        first, current = history[0], history[-1]
        now = {p["id"]: (p["char_start"], p["char_end"]) for p in current["paragraphs"] if p.get("id")}
        before = {p["id"] for p in first["paragraphs"] if p.get("id")}
        report["versions"].append({
            "version_id": version_id, "parser_version": current["parser_version"],
            "hierarchy_reliable": {"before": first["hierarchy_reliable"], "now": current["hierarchy_reliable"]},
            "paragraph_ids": {"before": len(before), "now": len(now), "no_longer_present": sorted(before - set(now)),
                              "new": sorted(set(now) - before)}})
        for assertion in _assertions_on(workflow, version_id):
            paragraph = (assertion.get("scope") or {}).get("paragraph")
            span = (assertion.get("span_start"), assertion.get("span_end"))
            if paragraph in now and now[paragraph] == span:
                report["assertions_unaffected"] += 1
                continue
            reason = ("its paragraph is not in the current structure" if paragraph not in now
                      else "its paragraph now covers a different span of the text")
            report["assertions_to_re_review"].append({
                "assertion_id": assertion["id"], "status": assertion["status"], "version_id": version_id,
                "paragraph": paragraph, "reason": reason})
    report["counts"] = {"versions_restructured": len(report["versions"]),
                        "assertions_to_re_review": len(report["assertions_to_re_review"]),
                        "assertions_unaffected": report["assertions_unaffected"]}
    return report


def assess(store, workflow, part_id: str, date_a: str, date_b: str) -> dict:
    """Compare ``part_id`` at two dates and list the assertions affected."""
    diff = store.diff(date_a, date_b, part_id)
    report = {"part_id": part_id, "from": date_a, "to": date_b, "status": STATUS,
              "note": ("Observed differences between ingested snapshots. Observation dates are not effective dates. "
                       "This report draws no legal conclusion; every listed assertion needs re-review by a person."),
              "sections": {"added": [d["provision_id"] for d in diff["added"]],
                           "removed": [d["provision_id"] for d in diff["removed"]],
                           "changed": [], "unchanged": len(diff["unchanged"]), "unknown": diff["unknown"]},
              "affected_assertions": []}
    for change in diff["changed"]:
        old, new = store.get_version(change["from_version"]), store.get_version(change["to_version"])
        before, after = _paragraph_texts(old), _paragraph_texts(new)
        paragraphs = {"changed": sorted(p for p in before if p in after and before[p] != after[p]),
                      "removed": sorted(p for p in before if p not in after),
                      "added": sorted(p for p in after if p not in before)}
        report["sections"]["changed"].append({
            "provision_id": change["provision_id"], "from_version": change["from_version"],
            "to_version": change["to_version"], "heading_changed": change["heading_changed"],
            "text_changed": change["text_changed"], "paragraphs": paragraphs,
            "hierarchy_reliable": bool(old["hierarchy_reliable"] and new["hierarchy_reliable"])})
        for item in _assertions_on(workflow, change["from_version"]):
            para = item["scope"].get("paragraph")
            if not para:
                effect = "paragraph_unknown"
            elif para in paragraphs["removed"]:
                effect = "paragraph_removed"
            elif para in paragraphs["changed"]:
                effect = "paragraph_text_changed"
            elif item["quote"] and after.get(para) == item["quote"]:
                effect = "paragraph_text_identical_in_new_version"
            else:
                effect = "paragraph_text_changed"
            report["affected_assertions"].append(_affected(item, "section_text_changed", effect))
    for removed in diff["removed"]:
        for item in _assertions_on(workflow, removed["from_version"]):
            report["affected_assertions"].append(_affected(item, "section_no_longer_shown", "section_removed"))
    events = [e for e in reconcile.change_events(store, part_id) if date_a < e["amendment_date"] <= date_b]
    report["change_events"] = {"rows": len(events), "amendment_dates": sorted({e["amendment_date"] for e in events})}
    proposals = []
    for day in report["change_events"]["amendment_dates"]:
        row = store.con.execute(
            "SELECT candidates, outcome_effective, outcome_any FROM link_proposals WHERE part_id=? AND amendment_date=? "
            "ORDER BY id DESC LIMIT 1", (part_id, day)).fetchone()
        if row:
            listed = json.loads(row[0])
            proposals.append({"amendment_date": day, "outcome_effective": row[1], "outcome_any": row[2],
                              "candidate_documents": [c["document_number"] for c in listed],
                              "candidates_with_later_documents": {
                                  c["document_number"]: c["later_documents"] for c in listed if c.get("later_documents")},
                              "review_status": "staged"})
    report["possible_causes"] = proposals
    by_status, by_effect = {}, {}
    for a in report["affected_assertions"]:
        by_status[a["status"]] = by_status.get(a["status"], 0) + 1
        by_effect[a["paragraph_effect"]] = by_effect.get(a["paragraph_effect"], 0) + 1
    report["counts"] = {"sections_added": len(report["sections"]["added"]),
                        "sections_removed": len(report["sections"]["removed"]),
                        "sections_changed": len(report["sections"]["changed"]),
                        "affected_assertions": len(report["affected_assertions"]),
                        "affected_approved_assertions": by_status.get("approved", 0),
                        "by_status": dict(sorted(by_status.items())), "by_paragraph_effect": dict(sorted(by_effect.items()))}
    return report


def _affected(item: dict, reason: str, effect: str) -> dict:
    return {"assertion_id": item["id"], "status": item["status"], "predicate": item["predicate"],
            "provision_id": item["subject"], "paragraph": item["scope"].get("paragraph"),
            "grounded_in": item["provision_version_id"], "reason": reason, "paragraph_effect": effect,
            "needs_re_review": True}


def digest(store, workflow, part_id: str) -> str:
    """Markdown change digest for a part: one entry per amendment date that can be compared."""
    lines = [f"# Change digest — {part_id}", "",
             "What the ingested eCFR snapshots show around each date in the eCFR change log. Dates are the "
             "source's and observation dates, not legal effective dates. Unreviewed.", ""]
    for entry in reconcile.compare_log_with_text(store, part_id):
        day = entry["amendment_date"]
        lines += [f"## {day}", ""]
        if entry["status"] == "not_comparable":
            lines += [f"- Change log rows: {entry['log_rows']}. Not comparable: {entry['reason']}.", ""]
            continue
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        report = assess(store, workflow, part_id, before, day)
        counts = report["counts"]
        verdict = "agree" if entry["status"] == "agrees" else "differ"
        lines += [f"- Change log rows: {entry['log_rows']}; log and text {verdict}.",
                  f"- Sections added {counts['sections_added']}, removed {counts['sections_removed']}, "
                  f"changed {counts['sections_changed']}."]
        if entry["in_log_with_only_a_pointer_change"]:
            lines.append("- Only an amendment pointer changed on: "
                         + ", ".join(f"`{p}`" for p in entry["in_log_with_only_a_pointer_change"]) + ".")
        if entry.get("in_log_with_only_a_note_change"):
            lines.append("- Only a source note changed (the text is the same) on: "
                         + ", ".join(f"`{p}`" for p in entry["in_log_with_only_a_note_change"]) + ".")
        for section in report["sections"]["changed"]:
            p = section["paragraphs"]
            lines.append(f"- `{section['provision_id']}`: paragraphs changed {len(p['changed'])}, "
                         f"added {len(p['added'])}, removed {len(p['removed'])}"
                         + ("; heading changed" if section["heading_changed"] else "") + ".")
        for cause in report["possible_causes"]:
            docs = ", ".join(cause["candidate_documents"]) or "none"
            lines.append(f"- Possible cause (unreviewed, nothing selected): Federal Register {docs}.")
            for number, followers in sorted((cause.get("candidates_with_later_documents") or {}).items()):
                lines.append(f"- Warning: {number} has later documents on the same docket or RIN "
                             f"({', '.join(followers)}). Unreviewed; one of them may correct, delay, stay or withdraw it.")
        lines.append(f"- Assertions needing re-review: {counts['affected_assertions']} "
                     f"({counts['affected_approved_assertions']} approved).")
        lines.append("")
    return "\n".join(lines)
