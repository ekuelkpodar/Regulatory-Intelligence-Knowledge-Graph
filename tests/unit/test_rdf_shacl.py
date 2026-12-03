import hashlib
from pathlib import Path

import pytest

from conftest import FIXTURES, ROOT, T0
from regkg import pilot
from regkg.graph import rdf_export
from regkg.ingest import ecfr
from regkg.ingest.http import HttpClient

pytest.importorskip("pyshacl")
import rdflib  # noqa: E402

SHACL = FIXTURES / "shacl"


@pytest.mark.parametrize("name", ["valid_approved.ttl", "candidate_from_proposed_rule_is_fine.ttl"])
def test_valid_graphs_conform(name):
    result = rdf_export.validate(SHACL / name)
    assert result["conforms"], result["messages"]


@pytest.mark.parametrize("name,message", [
    ("approved_without_reviewer.ttl", "approved assertion has no recorded reviewer"),
    ("approved_without_approver.ttl", "approved assertion has no recorded approver"),
    ("self_approved.ttl", "separation of duties"),
    ("approved_without_span.ttl", "not grounded in a provision version"),
    ("approved_from_proposed_rule.ttl", "not codified text"),
    ("unknown_status.ttl", "exactly one known review status"),
    ("grounded_in_unknown_version.ttl", "groundedIn must point at a known provision version"),
    ("quote_without_span.ttl", "must be given together"),
    ("inverted_validity.ttl", "validFrom is later than validTo"),
    ("version_without_artifact.ttl", "traceable to at least one raw artifact hash"),
])
def test_each_defect_is_reported_with_its_own_message(name, message):
    result = rdf_export.validate(SHACL / name)
    assert not result["conforms"]
    assert any(message in m for m in result["messages"]), result["messages"]


def test_ontologies_and_seed_graph_parse():
    for path in ("ontology/schema.ttl", "ontology/regkg-core.ttl", "ontology/shapes.ttl", "data/graph.ttl"):
        assert len(rdflib.Graph().parse(str(ROOT / path), format="turtle")) > 0
    seed = rdflib.Graph().parse(str(ROOT / "data" / "graph.ttl"), format="turtle")
    statements = list(seed.subjects(rdflib.RDF.type, rdflib.RDF.Statement))
    assert len(statements) == 403


def test_every_proposed_predicate_is_declared():
    core = rdflib.Graph().parse(str(ROOT / "ontology" / "regkg-core.ttl"), format="turtle")
    ns = rdflib.Namespace("https://example.org/regkg/")
    proposed = ["HAS_VERSION", "CONTAINS_PROVISION", "AMENDS", "REPEALS", "SUPERSEDES", "CITES",
                "INCORPORATES_STANDARD", "HAS_OBLIGATION", "HAS_CONDITION", "HAS_EXCEPTION", "OPERATES_IN",
                "PERFORMS_ACTIVITY", "HOLDS_LICENSE", "IMPLEMENTS_CONTROL", "MITIGATES_RISK", "EVIDENCED_BY",
                "ENFORCED_BY", "SUBJECT_OF_ACTION"]
    for name in proposed:
        assert (ns[name], rdflib.RDF.type, rdflib.OWL.ObjectProperty) in core, name
    from regkg.review.workflow import ADVISORY_PREDICATES, BINDING_PREDICATES
    binding = {str(s).rsplit("/", 1)[1] for s in core.subjects(rdflib.RDF.type, ns.BindingPredicate)}
    advisory = {str(s).rsplit("/", 1)[1] for s in core.subjects(rdflib.RDF.type, ns.AdvisoryPredicate)}
    assert binding == BINDING_PREDICATES and advisory == ADVISORY_PREDICATES   # code and ontology agree


@pytest.fixture(scope="module")
def pilot_run(tmp_path_factory):
    work = tmp_path_factory.mktemp("pilot")
    return work, pilot.run(work)


def test_pilot_exports_conform_and_keep_approved_apart(pilot_run):
    work, report = pilot_run
    assert report["shacl"]["approved"]["conforms"] and report["shacl"]["unapproved"]["conforms"]
    approved = rdflib.Graph().parse(report["export"]["approved"]["path"], format="turtle")
    unapproved = rdflib.Graph().parse(report["export"]["unapproved"]["path"], format="turtle")
    status = rdflib.URIRef("https://example.org/regkg/reviewStatus")
    assert {str(o) for o in approved.objects(None, status)} == {"approved"}
    assert "approved" not in {str(o) for o in unapproved.objects(None, status)}
    assert len(list(approved.subjects(status, None))) == 3 and len(list(unapproved.subjects(status, None))) == 4


def test_pilot_outcomes(pilot_run):
    _work, report = pilot_run
    statuses = {d["key"]: d["status"] for d in report["decisions"]}
    assert statuses == {"duty_records": "approved", "retention": "approved", "scope_condition": "approved",
                        "small_volume_exception": "candidate", "importer_permission": "rejected",
                        "proposed_duty": "reviewed", "evidence_suggestion": "candidate"}
    assert [r["key"] for r in report["refusals"]] == ["proposed_duty"]
    assert report["raw_store"]["ok"] and report["store_integrity"]["ok"]
    assert report["diff_jan_to_mar"]["added"] == ["/us/cfr/t99/s900.6"]
    assert report["diff_jan_to_mar"]["removed"] == ["/us/cfr/t99/s900.5"]


def test_pilot_is_deterministic(pilot_run, tmp_path):
    work, _report = pilot_run
    pilot.run(tmp_path)
    digest = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    for name in ("approved.ttl", "unapproved.ttl", "review_queue.json"):
        assert digest(work / "export" / name) == digest(tmp_path / "export" / name)
    assert (work / "raw" / "manifest.jsonl").read_bytes() == (tmp_path / "raw" / "manifest.jsonl").read_bytes()


def test_pilot_rerun_on_the_same_workdir_adds_nothing(pilot_run):
    work, first = pilot_run
    second = pilot.run(work)
    assert all(i["already_recorded"] for i in second["ingest"])
    assert second["approved"] == first["approved"] and second["queue"] == first["queue"]


def test_ecfr_adapter_with_a_mock_transport(raw, store):
    body = (FIXTURES / "ecfr" / "title-99_2026-01-15.xml").read_bytes()
    seen = []

    def transport(url, headers, timeout):
        seen.append((url, headers))
        if url.endswith("titles.json"):
            return 200, {}, b'{"titles": [{"number": 99}]}'
        if "/versions/" in url:
            return 200, {"Content-Type": "application/json"}, b'{"content_versions": [{"identifier": "900.3", "amendment_date": "2026-03-01", "issue_date": "2026-03-03", "substantive": true, "removed": false}]}'
        return 200, {"Content-Type": "application/xml"}, body

    client = HttpClient(transport, min_interval=0, sleep=lambda s: None)
    assert ecfr.health_check(client)["ok"]
    got = ecfr.fetch(client, 99, "900", "2026-01-15")
    assert got["source_url"] == "https://www.ecfr.gov/api/versioner/v1/full/2026-01-15/title-99.xml?part=900"
    assert seen[-1][1]["Accept-Encoding"] == "gzip"       # the endpoint refuses requests without it
    data = got.pop("data")
    result = ecfr.normalize(data, raw=raw, store=store, retrieved_at=T0, recorded_at=T0, **got)
    assert result["status"] == "ingested" and result["sections"] == 5
    record = raw.manifest()[0]
    assert record["source_version"] == "2026-01-15" and record["source_version_basis"] == "ecfr_point_in_time_request"
    assert record["http_status"] == 200 and record["content_type"] == "application/xml"
    assert store.as_of("/us/cfr/t99/s900.1", "2026-01-15")["basis"] == "ecfr_point_in_time_request"
    rows = ecfr.discover(client, raw, 99, "900")
    assert rows[0]["amendment_date"] != rows[0]["issue_date"]      # kept as separate facts by the caller
    assert ecfr.checkpoint(store, "/us/cfr/t99/pt900") == {"part_id": "/us/cfr/t99/pt900",
                                                          "snapshot_dates": ["2026-01-15"], "latest": "2026-01-15"}
    down = HttpClient(lambda u, h, t: (503, {}, b""), min_interval=0, sleep=lambda s: None, max_attempts=2)
    assert ecfr.health_check(down) == {"source_id": "ecfr_versioner_v1", "ok": False, "error": "HTTP 503",
                                       "url": "https://www.ecfr.gov/api/versioner/v1/titles.json"}


def test_cli_refuses_network_without_live_flag(tmp_path, capsys):
    from regkg.__main__ import main
    assert main(["--workdir", str(tmp_path), "fetch-ecfr", "--title", "21", "--part", "803", "--date", "2026-12-01"]) == 2
    assert main(["--workdir", str(tmp_path), "health"]) == 2
    assert "without --live" in capsys.readouterr().err
    assert not (tmp_path / "raw").exists()


def test_cli_local_commands(tmp_path, capsys):
    from regkg.__main__ import main
    fixture = str(FIXTURES / "ecfr" / "title-99_2026-01-15.xml")
    common = ["--workdir", str(tmp_path)]
    assert main(common + ["ingest-xml", fixture, "--snapshot-date", "2026-01-15", "--snapshot-basis",
                          "fixture_declared", "--source-url", "fixture://x"]) == 0
    assert main(common + ["ingest-xml", str(FIXTURES / "ecfr" / "malformed.xml"), "--snapshot-date", "2026-01-15",
                          "--snapshot-basis", "fixture_declared", "--source-url", "fixture://bad"]) == 1
    assert main(common + ["as-of", "/us/cfr/t99/s900.3", "2026-01-15"]) == 0
    assert '"state": "present"' in capsys.readouterr().out
    assert main(common + ["verify-raw"]) == 0
    assert main(common + ["approved"]) == 0
