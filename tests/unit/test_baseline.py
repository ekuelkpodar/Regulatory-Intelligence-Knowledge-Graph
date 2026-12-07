"""The v0.1 seed layer stays reproducible and never claims verification."""
import hashlib
import json
import sqlite3

import build
import make_explorer
import query
from conftest import ROOT


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_committed_exports_regenerate_byte_identically(data_copy, expected_baseline):
    assert sha(ROOT / "data" / "seed.psv") == expected_baseline["seed_sha256"]
    build.build(data_copy)
    for name, digest in expected_baseline["export_sha256"].items():
        assert sha(data_copy / name) == digest, f"{name} is not reproducible from the seed"
        assert sha(ROOT / "data" / name) == digest, f"committed {name} is out of date"


def test_build_is_deterministic(data_copy):
    build.build(data_copy)
    first = {p.name: sha(p) for p in data_copy.iterdir() if p.suffix in (".csv", ".json", ".ttl")}
    build.build(data_copy)
    assert first == {p.name: sha(p) for p in data_copy.iterdir() if p.suffix in (".csv", ".json", ".ttl")}


def test_explorer_is_the_supplied_v01_file_with_only_its_title_changed(expected_baseline):
    html = make_explorer.render(build.read_seed(ROOT / "data" / "seed.psv"))
    assert hashlib.sha256(html.encode()).hexdigest() == expected_baseline["explorer_sha256"]
    assert (ROOT / "explorer.html").read_bytes() == html.encode()
    # the page title was renamed on purpose (session 22); putting the supplied title back gives the supplied bytes
    supplied, now = expected_baseline["explorer_title_supplied"], expected_baseline["explorer_title_now"]
    assert html.count(now) == 1 and supplied not in html
    restored = html.replace(now, supplied).encode()
    assert restored == (ROOT / "docs" / "handoff" / "explorer_v0.1.html").read_bytes()
    assert hashlib.sha256(restored).hexdigest() == expected_baseline["explorer_supplied_v0.1_sha256"]


def test_handoff_checksums_still_match():
    for line in (ROOT / "docs" / "handoff" / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split()
        local = {"explorer.html": "docs/handoff/explorer_v0.1.html", "README.md": "docs/handoff/README_v0.1.md",
                 "CLAUDE.md": None,  # CLAUDE.md is a living file; its original hash is kept for reference only
                 "Regulatory_Intelligence_Claude_Handoff.md": "Regulatory_Intelligence_Claude_Handoff.md",
                 "Regulatory_Intelligence_Claude_Handoff.docx": "docs/handoff/Regulatory_Intelligence_Claude_Handoff.docx"}[name]
        if local:
            assert sha(ROOT / local) == digest, name


def test_seed_counts_for_the_pinned_fixture(expected_baseline):
    summary = json.loads((ROOT / "data" / "summary.json").read_text())
    by_type = summary["nodes_by_type"]
    assert (by_type["Industry"], by_type["Authority"], by_type["Instrument"]) == (45, 34, 57)
    assert (by_type["ObligationSummary"], by_type["Risk"], by_type["EvidenceExample"], by_type["Jurisdiction"]) == (57, 40, 55, 1)
    assert summary["industry_instrument_mappings"] == 59
    # six of the seven predicate counts match the handoff exactly; HAS_SOURCE cannot (see BASELINE_AUDIT.md)
    preds = summary["edges_by_predicate"]
    assert {k: preds[k] for k in preds if k != "HAS_SOURCE"} == {
        "POTENTIALLY_SUBJECT_TO": 59, "OVERSEES_OR_PUBLISHES": 57, "HAS_SUMMARY": 59, "ADDRESSES_RISK": 57,
        "SUGGESTED_EVIDENCE": 57, "IN_JURISDICTION": 57}
    documented = expected_baseline["handoff_documented_counts"]
    assert documented["nodes"] - summary["nodes"] == documented["source_nodes"] - by_type["Source"] == 3
    assert documented["edges"] - summary["edges"] == documented["HAS_SOURCE"] - preds["HAS_SOURCE"] == 6


def test_no_dangling_ids_and_inferred_edges_are_labelled():
    graph = json.loads((ROOT / "data" / "graph.json").read_text())
    ids = {n["id"] for n in graph["nodes"]}
    assert len(ids) == len(graph["nodes"])
    assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
    statuses = {e["review_status"] for e in graph["edges"]}
    assert statuses == {"source_family_checked", "part_level_pointer_unverified", "analyst_inference"}
    for edge in graph["edges"]:
        inferred = edge["predicate"] in ("ADDRESSES_RISK", "SUGGESTED_EVIDENCE")
        assert (edge["review_status"] == "analyst_inference") == inferred


def test_rdf_has_only_reified_statements_no_bare_applicability_triples():
    ttl = (ROOT / "data" / "graph.ttl").read_text()
    for predicate in ("POTENTIALLY_SUBJECT_TO", "HAS_SUMMARY", "ADDRESSES_RISK"):
        for line in ttl.splitlines():
            if f"regkg:{predicate}" in line:
                assert line.strip().startswith("rdf:predicate"), line
    assert "APPLIES_TO" not in ttl


def test_authority_roles_are_not_all_regulators():
    nodes = json.loads((ROOT / "data" / "graph.json").read_text())["nodes"]
    roles = {n["label"]: n["properties"]["role"] for n in nodes if n["type"] == "Authority"}
    assert roles["NIST"] == "standards_developer" and roles["GSA"] == "program_administrator"
    assert roles["FDA"] == "oversight_organization"


def test_seed_sqlite_integrity(data_copy):
    build.build(data_copy)
    con = sqlite3.connect(data_copy / "regulatory_kg.sqlite")
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()


def test_seed_rejects_malformed_rows(tmp_path):
    import pytest
    good = (ROOT / "data" / "seed.psv").read_text().splitlines()
    for bad in ("a|b|c", good[1].rsplit("|", 1)[0] + "|verified", good[1].replace("NRC", "", 1)):
        path = tmp_path / "seed.psv"
        path.write_text(good[0] + "\n" + bad + "\n")
        with pytest.raises(ValueError):
            build.read_seed(path)


def test_query_filters():
    rows = build.read_seed(ROOT / "data" / "seed.psv")
    assert len(query.select(rows, industry="Healthcare")) == 3
    assert len(query.select(rows, authority="FDA")) == 8
    assert len(query.select(rows, risk="Money laundering")) == 4
    assert query.select(rows, industry="no such industry") == []
