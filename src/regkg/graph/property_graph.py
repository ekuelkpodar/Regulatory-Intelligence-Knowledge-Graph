"""Property-graph projection of the canonical store, as CSV for Neo4j or any graph tool.

Rebuilt from the canonical store on every run and deterministic for a given
store. Approved assertions go into ``nodes.csv`` / ``edges.csv``; everything
that is not approved goes into ``unapproved_nodes.csv`` / ``unapproved_edges.csv``
so a loader cannot mix the two by accident. ``queries/neo4j_canonical.cypher``
loads the files; it has not been run against a live Neo4j instance.

Dates on HAS_VERSION edges are observation dates, not effective dates.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .. import citations

NODE_FIELDS = ("id", "label", "name", "properties")
EDGE_FIELDS = ("source", "type", "target", "properties")


def _props(**values) -> str:
    """JSON for the ``properties`` column, written without ``\\"`` or ``\\\\``.

    Neo4j's LOAD CSV reads a backslash before a quote as an escape and then fails on
    the field (found by loading a real export). Quotes and backslashes inside strings
    are therefore written as ``\\u0022`` and ``\\u005c``, which is the same JSON.
    """
    text = json.dumps({k: v for k, v in values.items() if v is not None}, sort_keys=True, ensure_ascii=False)
    return text.replace("\\\\", "\\u005c").replace('\\"', "\\u0022")


def _json_or_text(value: str):
    """An assertion's object is stored as text; when that text is JSON, nest it instead of quoting it twice."""
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return value
    return parsed if isinstance(parsed, (dict, list)) else value


def _write(path: Path, fields, rows) -> int:
    rows = sorted(set(rows))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)
    return len(rows)


def _assertion_rows(item: dict, known_versions: set, provision_ids: set = frozenset()) -> tuple:
    """Nodes and edges for one assertion. The first node is the assertion; a claim that quotes an amending
    document also gets a node for that document, so its subject edge has something to point at."""
    node = (item["id"], "Assertion", f"{item['predicate']} ({item['status']})", _props(
        predicate=item["predicate"], object=_json_or_text(item["object"]), status=item["status"], scope=item["scope"],
        jurisdiction=item["jurisdiction"], source_legal_status=item["source_legal_status"], method=item["method"],
        span_start=item["span_start"], span_end=item["span_end"], valid_from=item["valid_from"],
        valid_to=item["valid_to"], created_by=item["created_by"]))
    edges = [(item["id"], "ASSERTION_SUBJECT", item["subject"], _props(predicate=item["predicate"]))]
    if item["provision_version_id"] in known_versions:
        edges.append((item["id"], "GROUNDED_IN", item["provision_version_id"],
                      _props(span_start=item["span_start"], span_end=item["span_end"])))
    if item["supersedes"]:
        edges.append((item["id"], "SUPERSEDES_ASSERTION", item["supersedes"], _props()))
    nodes = [node]
    evidence = item.get("document_evidence") or []
    if evidence:
        nodes.append((item["subject"], "FrDocument", evidence[0]["document_number"], _props(
            document_number=evidence[0]["document_number"], document_class=evidence[0]["document_class"],
            publication_date=(item["scope"] or {}).get("publication_date"))))
        for row in evidence:
            edges.append((item["id"], "QUOTES_DOCUMENT", item["subject"], _props(
                role=row["role"], artifact_sha256=row["artifact_sha256"], text_sha256=row["text_sha256"],
                span_start=row["span_start"], span_end=row["span_end"])))
        if item["predicate"] == "AMENDS" and item["object"] in provision_ids:
            edges.append((item["id"], "ASSERTION_OBJECT", item["object"], _props(predicate=item["predicate"])))
    return nodes, edges


def export(store, workflow, out_dir) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    nodes, edges = [], []
    provision_ids = set()
    for row in store.con.execute("SELECT * FROM provisions ORDER BY id"):
        provision_ids.add(row["id"])
        nodes.append((row["id"], "Part" if row["kind"] == "part" else "Section", row["citation"], _props(
            citation=row["citation"], jurisdiction=row["jurisdiction"], corpus=row["corpus"], title=row["title"],
            part=row["part"], section=row["section"])))
        if row["parent_id"]:
            edges.append((row["id"], "PART_OF", row["parent_id"], _props()))
    versions = set()
    for row in store.con.execute(
            "SELECT v.id, v.provision_id, v.heading, v.text_sha256, v.hierarchy_reliable, "
            "MIN(o.snapshot_date) AS first_observed, MAX(o.snapshot_date) AS last_observed "
            "FROM provision_versions v JOIN observations o ON o.version_id = v.id GROUP BY v.id ORDER BY v.id"):
        versions.add(row["id"])
        nodes.append((row["id"], "ProvisionVersion", row["heading"], _props(
            heading=row["heading"], text_sha256=row["text_sha256"],
            hierarchy_reliable=store.get_version(row["id"])["hierarchy_reliable"])))
        edges.append((row["provision_id"], "HAS_VERSION", row["id"], _props(
            first_observed=row["first_observed"], last_observed=row["last_observed"],
            date_meaning="observation dates, not effective dates")))
    for row in store.con.execute("SELECT * FROM change_events ORDER BY id"):
        event_id = f"change_event/{row['id']}"
        nodes.append((event_id, "ChangeEvent", f"{row['identifier']} {row['amendment_date']}", _props(
            identifier=row["identifier"], unit_type=row["unit_type"], amendment_date=row["amendment_date"],
            issue_date=row["issue_date"], substantive=row["substantive"], removed=row["removed"],
            source_id=row["source_id"], review_status=row["review_status"])))
        target = row["provision_id"] if row["provision_id"] in provision_ids else row["part_id"]
        if target in provision_ids:
            edges.append((event_id, "CHANGE_REPORTED_FOR", target, _props()))
    # Cross-references found in the text the latest snapshot shows. A reference to a provision
    # outside the ingested corpus is counted but gets no edge: there is no node to point at.
    cites_outside = 0
    for ref in citations.edges(store, latest_only=True):
        if ref["target_id"] in provision_ids:
            edges.append((ref["version_id"], "CITES", ref["target_id"], _props(mentions=ref["mentions"])))
        else:
            cites_outside += 1

    approved_nodes, approved_edges, other_nodes, other_edges = [], [], [], []
    approved_ids = {a["id"] for a in workflow.approved()}
    for (aid,) in store.con.execute("SELECT id FROM assertions ORDER BY id").fetchall():
        item = workflow.get(aid)
        item_nodes, item_edges = _assertion_rows(item, versions, provision_ids)
        if aid in approved_ids:
            approved_nodes += item_nodes
            approved_edges += item_edges
        else:
            other_nodes += item_nodes
            other_edges += item_edges
    approved_nodes, other_nodes = sorted(set(approved_nodes)), sorted(set(other_nodes))
    counts = {
        "nodes": _write(out_dir / "nodes.csv", NODE_FIELDS, nodes + approved_nodes),
        "edges": _write(out_dir / "edges.csv", EDGE_FIELDS, edges + approved_edges),
        "unapproved_nodes": _write(out_dir / "unapproved_nodes.csv", NODE_FIELDS, other_nodes),
        "unapproved_edges": _write(out_dir / "unapproved_edges.csv", EDGE_FIELDS, other_edges),
    }
    known = {n[0] for n in nodes + approved_nodes + other_nodes}
    dangling = sorted({e[2] for e in edges + approved_edges + other_edges if e[2] not in known}
                      | {e[0] for e in edges + approved_edges + other_edges if e[0] not in known})
    return {"out_dir": str(out_dir), **counts,
            "approved_assertions": sum(n[1] == "Assertion" for n in approved_nodes),
            "unapproved_assertions": sum(n[1] == "Assertion" for n in other_nodes), "cites_edges": sum(e[1] == "CITES" for e in edges),
            "citations_to_provisions_outside_the_corpus": cites_outside, "dangling_references": dangling}
