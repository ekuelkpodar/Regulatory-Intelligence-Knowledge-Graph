"""Deterministic RDF (Turtle) projection of the canonical store, plus optional SHACL validation.

The projection is a rebuildable derivative, never a source of truth. Approved
and non-approved assertions go to separate files so that a consumer loading
``approved.ttl`` cannot pick up a candidate by accident. Each file carries the
provisions and versions its assertions refer to, so it validates on its own.
"""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

NS = "https://example.org/regkg/"  # placeholder namespace
PREFIXES = (
    f"@prefix regkg: <{NS}> .\n"
    "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n\n"
)
ONTOLOGY_DIR = Path(__file__).resolve().parents[3] / "ontology"


def iri(identifier: str) -> str:
    return f"<{NS}id/{urllib.parse.quote(identifier.lstrip('/'), safe='/')}>"


def lit(value, datatype: str = None) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{text}"' + (f"^^xsd:{datatype}" if datatype else "")


def _block(subject: str, pairs: list) -> str:
    return subject + " " + " ;\n    ".join(f"{p} {o}" for p, o in pairs) + " .\n"


def _provision_blocks(store, version_ids) -> list:
    blocks, provisions = [], set()
    for vid in sorted(version_ids):
        v = store.get_version(vid)
        provisions.add(v["provision_id"])
        obs = store.con.execute(
            "SELECT MIN(snapshot_date), MAX(snapshot_date) FROM observations WHERE version_id=?", (vid,)).fetchone()
        artifacts = [r[0] for r in store.con.execute(
            "SELECT DISTINCT artifact_sha256 FROM observations WHERE version_id=? ORDER BY 1", (vid,))]
        pairs = [("a", "regkg:ProvisionVersion"), ("regkg:versionOf", iri(v["provision_id"])),
                 ("regkg:textSha256", lit(v["text_sha256"])), ("regkg:heading", lit(v["heading"])),
                 ("regkg:text", lit(v["text"]))]
        pairs += [("regkg:observedInArtifact", lit(a)) for a in artifacts]
        if obs[0]:
            pairs += [("regkg:firstObserved", lit(obs[0], "date")), ("regkg:lastObserved", lit(obs[1], "date"))]
        blocks.append(_block(iri(vid), pairs))
    for pid in sorted(provisions):
        row = store.con.execute("SELECT * FROM provisions WHERE id=?", (pid,)).fetchone()
        pairs = [("a", "regkg:LegalProvision"), ("regkg:citation", lit(row["citation"]))]
        if row["parent_id"]:
            pairs.append(("regkg:partOf", iri(row["parent_id"])))
        blocks.append(_block(iri(pid), pairs))
    return blocks


def _assertion_block(item: dict, history: list) -> str:
    pairs = [("a", "regkg:Assertion"), ("regkg:assertionSubject", iri(item["subject"])),
             ("regkg:assertionPredicate", f"regkg:{item['predicate']}"),
             ("regkg:assertionObject", lit(item["object"])),
             ("regkg:assertionScope", lit(json.dumps(item["scope"], sort_keys=True))),
             ("regkg:reviewStatus", lit(item["status"])),
             ("regkg:sourceLegalStatus", lit(item["source_legal_status"])),
             ("regkg:method", lit(item["method"])), ("regkg:extractedBy", lit(item["created_by"])),
             ("regkg:recordedAt", lit(item["recorded_at"], "dateTime"))]
    if item["provision_version_id"]:
        pairs.append(("regkg:groundedIn", iri(item["provision_version_id"])))
    if item["quote"] is not None:
        pairs += [("regkg:quote", lit(item["quote"])), ("regkg:spanStart", lit(item["span_start"], "integer")),
                  ("regkg:spanEnd", lit(item["span_end"], "integer"))]
    if item["valid_from"]:
        pairs.append(("regkg:validFrom", lit(item["valid_from"], "date")))
    if item["valid_to"]:
        pairs.append(("regkg:validTo", lit(item["valid_to"], "date")))
    if item["confidence"] is not None:
        pairs.append(("regkg:confidence", lit(item["confidence"], "decimal")))
    if item["supersedes"]:
        pairs.append(("regkg:supersedesAssertion", iri(item["supersedes"])))
    for actor in sorted({e["actor"] for e in history if e["to_status"] == "reviewed"}):
        pairs.append(("regkg:reviewedBy", lit(actor)))
    for actor in sorted({e["actor"] for e in history if e["to_status"] == "approved"}):
        pairs.append(("regkg:approvedBy", lit(actor)))
    blocks = []
    for number, row in enumerate(item.get("document_evidence") or [], start=1):
        node = iri(f"{item['id']}/evidence/{number}")
        pairs.append(("regkg:documentEvidence", node))
        blocks.append(_block(node, [
            ("a", "regkg:DocumentEvidence"), ("regkg:evidenceRole", lit(row["role"])),
            ("regkg:evidenceSource", lit(row["source_id"])), ("regkg:documentNumber", lit(row["document_number"])),
            ("regkg:documentClass", lit(row["document_class"])), ("regkg:artifactSha256", lit(row["artifact_sha256"])),
            ("regkg:textMethod", lit(row["text_method"])), ("regkg:evidenceTextSha256", lit(row["text_sha256"])),
            ("regkg:evidenceQuote", lit(row["quote"])), ("regkg:evidenceStart", lit(row["span_start"], "integer")),
            ("regkg:evidenceEnd", lit(row["span_end"], "integer"))]))
    return "\n".join([_block(iri(item["id"]), pairs)] + blocks)


def export(store, workflow, out_dir) -> dict:
    """Write approved.ttl and unapproved.ttl. Returns paths and counts."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = {"approved": [], "unapproved": []}
    for (aid,) in store.con.execute("SELECT id FROM assertions ORDER BY id").fetchall():
        item = workflow.get(aid)
        groups["approved" if item["status"] == "approved" else "unapproved"].append(item)
    result = {}
    for name, items in groups.items():
        header = (f"# RegKG canonical projection: {name} assertions. Rebuildable derivative; not a source of truth.\n"
                  + ("" if name == "approved" else
                     "# NOTHING in this file is approved. Do not present these claims as verified.\n"))
        versions = {i["provision_version_id"] for i in items if i["provision_version_id"]}
        blocks = _provision_blocks(store, versions) + [_assertion_block(i, workflow.history(i["id"])) for i in items]
        path = out_dir / f"{name}.ttl"
        path.write_text(header + PREFIXES + "\n".join(blocks), encoding="utf-8", newline="\n")
        result[name] = {"path": str(path), "assertions": len(items)}
    return result


def validate(data_path, ontology_dir: Path = None) -> dict:
    """SHACL-validate a Turtle file. Needs the optional 'semantic' dependencies."""
    try:
        import pyshacl
        import rdflib
    except ImportError:
        return {"validated": False, "reason": "rdflib/pyshacl not installed (pip install '.[semantic]')"}
    ontology_dir = Path(ontology_dir or ONTOLOGY_DIR)
    data = rdflib.Graph().parse(str(data_path), format="turtle")
    # predicate classes (BindingPredicate ...) must sit in the data graph for the SPARQL constraints
    for name in ("schema.ttl", "regkg-core.ttl"):
        data.parse(str(ontology_dir / name), format="turtle")
    shapes = rdflib.Graph().parse(str(ontology_dir / "shapes.ttl"), format="turtle")
    conforms, report, _text = pyshacl.validate(data, shacl_graph=shapes, inference="none", advanced=True)
    sh = rdflib.Namespace("http://www.w3.org/ns/shacl#")
    messages = sorted({str(m) for r in report.subjects(rdflib.RDF.type, sh.ValidationResult)
                       for m in report.objects(r, sh.resultMessage)})
    violations = len(list(report.subjects(rdflib.RDF.type, sh.ValidationResult)))
    return {"validated": True, "conforms": bool(conforms), "violations": violations, "messages": messages}
