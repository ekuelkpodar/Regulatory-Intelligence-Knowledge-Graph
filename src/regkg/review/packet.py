"""Review packet: the queue as a document a reviewer can read and act on.

The packet quotes provision text, so it is written to the working directory and
is not committed. Each entry ends with the commands that record a decision.
"""
from __future__ import annotations

import json


def render(store, workflow, *, part_id: str = None, workdir: str = None) -> str:
    items = [i for i in workflow.queue()
             if not part_id or i["subject"] == part_id or i["subject"].startswith(part_id.replace("/pt", "/s") + ".")]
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
                  f"- Provision: `{item['subject']}`" + (f", paragraph `{item['scope'].get('paragraph')}`"
                                                        if item["scope"].get("paragraph") else ""),
                  f"- Status: {item['status']}; method: {item['method']}; created by: {item['created_by']}",
                  f"- Source: {item['source_legal_status']}; version `{item['provision_version_id']}`; "
                  f"characters {item['span_start']}–{item['span_end']}",
                  f"- Proposed: `{json.dumps(obj, sort_keys=True) if not isinstance(obj, str) else obj}`", ""]
        if item["quote"]:
            lines += ["> " + item["quote"].replace("\n", "\n> "), ""]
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
