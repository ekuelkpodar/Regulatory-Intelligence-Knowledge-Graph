"""Review packet: the queue as a document a reviewer can read and act on.

The packet quotes provision text, so it is written to the working directory and
is not committed. Each entry ends with the commands that record a decision.
"""
from __future__ import annotations

import json


def concerns(item: dict, part_id: str) -> bool:
    """Whether an assertion is about a provision of ``part_id``: as its subject, or as what a document amends or dates."""
    prefix = part_id.replace("/pt", "/s") + "."
    applies = (item.get("scope") or {}).get("applies_to")
    targets = [item["subject"]] + ([item["object"]] if item["predicate"] == "AMENDS" else []) \
        + (applies if isinstance(applies, list) else [])
    return any(t == part_id or t.startswith(prefix) for t in targets)


def render(store, workflow, *, part_id: str = None, workdir: str = None) -> str:
    items = [i for i in workflow.queue() if not part_id or concerns(i, part_id)]
    lines = ["# Review packet", "",
             f"{len(items)} assertion(s) awaiting a decision" + (f" for {part_id}" if part_id else "") + ".", "",
             "Every entry is a candidate. None is a verified duty until a reviewer and then an approver accept it. "
             "The person who created a candidate cannot review it.", ""]
    for item in sorted(items, key=lambda i: (i["subject"], i["span_start"] if i["span_start"] is not None else -1,
                                             i["predicate"], i["id"])):
        try:
            obj = json.loads(item["object"])
        except ValueError:
            obj = item["object"]
        lines += [f"## {item['id']} — {item['predicate']}", "",
                  f"- {'Document' if item['document_evidence'] else 'Provision'}: `{item['subject']}`"
                  + (f", paragraph `{item['scope'].get('paragraph')}`" if item["scope"].get("paragraph") else ""),
                  f"- Status: {item['status']}; method: {item['method']}; created by: {item['created_by']}"]
        if item["document_evidence"]:
            lines += [f"- Source: {item['source_legal_status']}; the claim quotes the document, not the CFR",
                      f"- Scope: `{json.dumps(item['scope'], sort_keys=True)}`"]
        else:
            lines += [f"- Source: {item['source_legal_status']}; version `{item['provision_version_id']}`; "
                      f"characters {item['span_start']}–{item['span_end']}"]
        lines += [f"- Proposed: `{json.dumps(obj, sort_keys=True) if not isinstance(obj, str) else obj}`", ""]
        if item["quote"]:
            lines += ["> " + item["quote"].replace("\n", "\n> "), ""]
        for row in item["document_evidence"]:
            lines += [f"Quoted from document {row['document_number']} ({row['document_class']}, {row['role']}), "
                      f"characters {row['span_start']}–{row['span_end']} of the text of artifact `{row['artifact_sha256']}`:",
                      "", "> " + row["quote"].replace("\n", "\n> "), ""]
        if item["provision_version_id"]:
            observed = store.con.execute(
                "SELECT MIN(snapshot_date), MAX(snapshot_date) FROM observations WHERE version_id=?",
                (item["provision_version_id"],)).fetchone()
            lines += [f"Observed in snapshots from {observed[0]} to {observed[1]} (observation dates, not effective dates).", ""]
        nxt = "reviewed" if item["status"] == "candidate" else "approved"
        role = "reviewer" if nxt == "reviewed" else "approver"
        cli = "python -m regkg" + (f" --workdir {workdir}" if workdir else "")
        lines += ["```sh", f"{cli} decide {item['id']} --to {nxt} --actor <your name> --role {role}",
                  f"{cli} decide {item['id']} --to rejected --actor <your name> --role reviewer --reason '<why>'",
                  "```", ""]
    return "\n".join(lines)
