#!/usr/bin/env python3
"""Build every v0.1 seed export from data/seed.psv (standard library only).

WARNING: this drops and recreates data/regulatory_kg.sqlite. It is a seed/local
working-copy tool. Never point it at a database holding review decisions or
other non-regenerable data (the canonical store lives elsewhere; see
src/regkg/store.py).

Outputs are deterministic for an identical seed: no timestamps, stable ordering,
label-derived SHA-256 identifiers. Those identifiers are *legacy* IDs; the
canonical ID strategy is described in docs/adr/0002-canonical-identifiers.md.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "0.1"
RELEASE_DATE = "2026-12-03"
NS = "https://example.org/regkg/"  # placeholder namespace; replace before publishing linked data
JURISDICTION = "United States"

SEED_COLUMNS = [
    "industry", "naics_hint", "authority", "instrument", "kind", "reference",
    "obligation_summary", "applicability", "risk", "evidence", "source_url", "review_status",
]
REVIEW_STATUSES = {"source_family_checked", "part_level_pointer_unverified"}

# Not every body in the seed is a government regulator. Roles are a curated
# classification of the seed's authority labels.
STANDARDS_DEVELOPERS = {"NIST", "NERC", "PCAOB"}
PROGRAM_ADMINISTRATORS = {"GSA"}

PREFIX = {
    "Industry": "ind", "Authority": "auth", "Instrument": "inst", "ObligationSummary": "obl",
    "Risk": "risk", "EvidenceExample": "evid", "Jurisdiction": "jur", "Source": "src",
}


def node_id(node_type: str, key: str) -> str:
    digest = hashlib.sha256(f"{node_type}|{key}".encode("utf-8")).hexdigest()[:12]
    return f"{PREFIX[node_type]}_{digest}"


def edge_id(source: str, predicate: str, target: str, scope: str) -> str:
    digest = hashlib.sha256(f"{source}|{predicate}|{target}|{scope}".encode("utf-8")).hexdigest()[:12]
    return f"edge_{digest}"


def authority_role(label: str) -> str:
    if label in STANDARDS_DEVELOPERS:
        return "standards_developer"
    if label in PROGRAM_ADMINISTRATORS:
        return "program_administrator"
    return "oversight_organization"


def read_seed(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="|", quoting=csv.QUOTE_NONE)
        header = next(reader)
        if header != SEED_COLUMNS:
            raise ValueError(f"unexpected seed header: {header}")
        rows = []
        for line_no, values in enumerate(reader, start=2):
            if not values:
                continue
            if len(values) != len(SEED_COLUMNS):
                raise ValueError(f"seed line {line_no}: expected {len(SEED_COLUMNS)} fields, got {len(values)}")
            row = dict(zip(SEED_COLUMNS, (v.strip() for v in values)))
            empty = [k for k, v in row.items() if not v]
            if empty:
                raise ValueError(f"seed line {line_no}: empty fields {empty}")
            if row["review_status"] not in REVIEW_STATUSES:
                raise ValueError(f"seed line {line_no}: unknown review_status {row['review_status']!r}")
            rows.append(row)
    return rows


def read_catalog(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def build_graph(rows: list[dict], catalog: list[dict]) -> tuple[list[dict], list[dict]]:
    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}

    def add_node(node_type: str, key: str, label: str, **props) -> str:
        nid = node_id(node_type, key)
        if nid in nodes:
            existing = nodes[nid]
            if existing["type"] != node_type or existing["label"] != label:
                raise ValueError(f"identifier collision on {nid}")
            for name, value in props.items():
                if existing["properties"].get(name, value) != value:
                    raise ValueError(f"conflicting {name!r} for {node_type} {label!r}")
                existing["properties"][name] = value
        else:
            nodes[nid] = {"id": nid, "type": node_type, "label": label, "properties": dict(props)}
        return nid

    def add_edge(source: str, predicate: str, target: str, scope: str, status: str, basis: str) -> None:
        eid = edge_id(source, predicate, target, scope)
        edges.setdefault(eid, {
            "id": eid, "source": source, "predicate": predicate, "target": target,
            "scope": scope, "review_status": status, "basis": basis,
        })

    jur = add_node("Jurisdiction", JURISDICTION, JURISDICTION, level="national")
    for row in rows:
        ind = add_node("Industry", row["industry"], row["industry"], naics_hint=row["naics_hint"])
        auth = add_node("Authority", row["authority"], row["authority"], role=authority_role(row["authority"]))
        inst = add_node("Instrument", row["instrument"], row["instrument"], kind=row["kind"],
                        reference=row["reference"], review_status=row["review_status"])
        obl = add_node("ObligationSummary", row["obligation_summary"], row["obligation_summary"])
        risk = add_node("Risk", row["risk"], row["risk"])
        evid = add_node("EvidenceExample", row["evidence"], row["evidence"])
        src = add_node("Source", row["source_url"], row["source_url"], url=row["source_url"], role="instrument_reference")
        status = row["review_status"]
        add_edge(ind, "POTENTIALLY_SUBJECT_TO", inst, row["applicability"], status, "curated_seed")
        add_edge(auth, "OVERSEES_OR_PUBLISHES", inst, "", status, "curated_seed")
        # One summary edge per industry mapping: the scope differs per mapping.
        add_edge(inst, "HAS_SUMMARY", obl, row["applicability"], status, "curated_seed")
        add_edge(inst, "ADDRESSES_RISK", risk, "", "analyst_inference", "analyst_inference")
        add_edge(inst, "SUGGESTED_EVIDENCE", evid, "", "analyst_inference", "analyst_inference")
        add_edge(inst, "IN_JURISDICTION", jur, "", status, "curated_seed")
        add_edge(inst, "HAS_SOURCE", src, "", status, "curated_seed")
    for entry in catalog:
        add_node("Source", entry["url"], entry["name"], url=entry["url"], role="expansion_catalog",
                 purpose=entry["purpose"])

    order = {name: i for i, name in enumerate(PREFIX)}
    node_list = sorted(nodes.values(), key=lambda n: (order[n["type"]], n["label"], n["id"]))
    edge_list = sorted(edges.values(), key=lambda e: (e["predicate"], e["source"], e["target"], e["scope"]))
    return node_list, edge_list


def summarize(rows: list[dict], nodes: list[dict], edges: list[dict]) -> dict:
    by_type: dict[str, int] = {}
    for node in nodes:
        by_type[node["type"]] = by_type.get(node["type"], 0) + 1
    by_predicate: dict[str, int] = {}
    for edge in edges:
        by_predicate[edge["predicate"]] = by_predicate.get(edge["predicate"], 0) + 1
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row["review_status"]] = by_status.get(row["review_status"], 0) + 1
    return {
        "release": RELEASE, "release_date": RELEASE_DATE, "jurisdiction": JURISDICTION,
        "industry_instrument_mappings": len(rows), "nodes": len(nodes), "edges": len(edges),
        "nodes_by_type": dict(sorted(by_type.items())),
        "edges_by_predicate": dict(sorted(by_predicate.items())),
        "mappings_by_review_status": dict(sorted(by_status.items())),
        "disclaimer": "Curated research seed. Potential applicability only; not legal advice.",
    }


def ttl_literal(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def write_ttl(path: Path, nodes: list[dict], edges: list[dict]) -> None:
    lines = [
        f"@prefix regkg: <{NS}> .",
        f"@prefix ent: <{NS}entity/> .",
        f"@prefix stmt: <{NS}statement/> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "",
    ]
    for node in nodes:
        parts = [f"ent:{node['id']} a regkg:{node['type']}", f"rdfs:label {ttl_literal(node['label'])}"]
        for name in sorted(node["properties"]):
            parts.append(f"regkg:{name} {ttl_literal(str(node['properties'][name]))}")
        lines.append(" ;\n    ".join(parts) + " .")
    lines.append("")
    # Reified statements only: no bare subject-predicate-object triples are
    # materialized, so scope and review status cannot be separated from a claim.
    for edge in edges:
        parts = [
            f"stmt:{edge['id']} a rdf:Statement",
            f"rdf:subject ent:{edge['source']}",
            f"rdf:predicate regkg:{edge['predicate']}",
            f"rdf:object ent:{edge['target']}",
            f"regkg:reviewStatus {ttl_literal(edge['review_status'])}",
            f"regkg:basis {ttl_literal(edge['basis'])}",
        ]
        if edge["scope"]:
            parts.append(f"regkg:scope {ttl_literal(edge['scope'])}")
        lines.append(" ;\n    ".join(parts) + " .")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_csv(path: Path, header: list[str], records: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(records)


def write_sqlite(path: Path, rows: list[dict], nodes: list[dict], edges: list[dict]) -> None:
    if path.exists():
        path.unlink()  # destructive by design: seed database only
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT NOT NULL, properties TEXT NOT NULL);
            CREATE TABLE edges (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL REFERENCES nodes(id),
                predicate TEXT NOT NULL,
                target TEXT NOT NULL REFERENCES nodes(id),
                scope TEXT NOT NULL,
                review_status TEXT NOT NULL,
                basis TEXT NOT NULL
            );
            CREATE TABLE industry_obligations (
                row_number INTEGER PRIMARY KEY,
                industry TEXT NOT NULL, naics_hint TEXT NOT NULL, authority TEXT NOT NULL,
                instrument TEXT NOT NULL, kind TEXT NOT NULL, reference TEXT NOT NULL,
                obligation_summary TEXT NOT NULL, applicability TEXT NOT NULL, risk TEXT NOT NULL,
                evidence TEXT NOT NULL, source_url TEXT NOT NULL, review_status TEXT NOT NULL
            );
            CREATE INDEX edges_source ON edges(source);
            CREATE INDEX edges_target ON edges(target);
            CREATE INDEX edges_predicate ON edges(predicate);
            """
        )
        con.executemany("INSERT INTO nodes VALUES (?,?,?,?)", [
            (n["id"], n["type"], n["label"], json.dumps(n["properties"], sort_keys=True)) for n in nodes])
        con.executemany("INSERT INTO edges VALUES (?,?,?,?,?,?,?)", [
            (e["id"], e["source"], e["predicate"], e["target"], e["scope"], e["review_status"], e["basis"]) for e in edges])
        con.executemany("INSERT INTO industry_obligations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (i, *[r[c] for c in SEED_COLUMNS]) for i, r in enumerate(rows, start=1)])
        con.commit()
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        violations = con.execute("PRAGMA foreign_key_check").fetchall()
        if integrity != "ok" or violations:
            raise RuntimeError(f"SQLite validation failed: {integrity}, {violations}")
    finally:
        con.close()


def build(data_dir: Path) -> dict:
    rows = read_seed(data_dir / "seed.psv")
    catalog = read_catalog(data_dir / "sources.csv")
    nodes, edges = build_graph(rows, catalog)
    ids = {n["id"] for n in nodes}
    dangling = [e["id"] for e in edges if e["source"] not in ids or e["target"] not in ids]
    if dangling:
        raise RuntimeError(f"dangling edge references: {dangling}")
    summary = summarize(rows, nodes, edges)

    write_csv(data_dir / "nodes.csv", ["id", "type", "label", "properties"],
              [[n["id"], n["type"], n["label"], json.dumps(n["properties"], sort_keys=True)] for n in nodes])
    write_csv(data_dir / "edges.csv", ["id", "source", "predicate", "target", "scope", "review_status", "basis"],
              [[e[k] for k in ("id", "source", "predicate", "target", "scope", "review_status", "basis")] for e in edges])
    write_csv(data_dir / "industry_obligations.csv", SEED_COLUMNS, [[r[c] for c in SEED_COLUMNS] for r in rows])
    (data_dir / "graph.json").write_text(
        json.dumps({"metadata": summary, "nodes": nodes, "edges": edges}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    (data_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8", newline="\n")
    write_ttl(data_dir / "graph.ttl", nodes, edges)
    write_sqlite(data_dir / "regulatory_kg.sqlite", rows, nodes, edges)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data",
                        help="directory holding seed.psv and sources.csv (exports are written here)")
    args = parser.parse_args()
    summary = build(args.data_dir)
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
