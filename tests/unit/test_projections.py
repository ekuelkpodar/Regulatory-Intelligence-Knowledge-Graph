"""Candidate generation, review commands, search, property-graph export, read-only API, rebuild from raw.

All on synthetic "Title 99" data; no network (the API test talks to a server on localhost only).
"""
import csv
import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import PART, T0
from regkg import api, corpus, pilot, search
from regkg.__main__ import main
from regkg.extract import modal
from regkg.graph import property_graph
from regkg.review import ReviewError, ReviewWorkflow, packet
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore
from test_corpus_reconcile import FakeEcfr, client

LATEST = "2026-06-01"


# -- deterministic candidate generator ---------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("(a) Each manufacturer must establish records.", [("HAS_OBLIGATION", "obligation", "must")]),
    ("(b) The owner shall keep a log.", [("HAS_OBLIGATION", "obligation", "shall")]),
    ("(c) You are required to register.", [("HAS_OBLIGATION", "obligation", "are required to")]),
    ("(d) You must not alter a record.", [("HAS_OBLIGATION", "prohibition", "must not")]),
    ("(e) A distributor may not ship it.", [("HAS_OBLIGATION", "prohibition", "may not")]),
    ("(f) This part does not apply to components.", [("HAS_EXCEPTION", "exception", "does not apply")]),
    ("(g) You must report unless we exempt you.", [("HAS_OBLIGATION", "obligation", "must"),
                                                   ("HAS_EXCEPTION", "exception", "unless")]),
    ("(h) You may request a meeting.", []),
    ("(i) Musty shallots are exceptional.", []),
])
def test_classify_matches_whole_phrases_only(text, expected):
    assert modal.classify(text) == expected


def test_candidates_quote_whole_paragraphs_and_are_never_approved(loaded):
    workflow = ReviewWorkflow(loaded)
    report = modal.propose_for_part(loaded, workflow, PART, as_of=LATEST, recorded_at=T0)
    assert report["counts"]["candidates"] == len(report["candidates"])   # none is possible: 29 CFR 1607
    assert workflow.approved() == []
    for cand in report["candidates"]:
        item = workflow.get(cand["assertion_id"])
        version = loaded.get_version(item["provision_version_id"])
        para = next(p for p in version["paragraphs"] if p["id"] == cand["paragraph"])
        assert item["status"] == "candidate" and item["source_legal_status"] == "codified"
        assert item["quote"] == version["text"][para["char_start"]:para["char_end"]]
        assert item["method"] == modal.METHOD and item["scope"] == {"paragraph": cand["paragraph"]}
        assert modal.classify(item["quote"])            # the matched phrase really is in the quote
    assert "quote" not in json.dumps(report) and "must establish" not in json.dumps(report)


def test_candidate_generation_is_idempotent(loaded):
    workflow = ReviewWorkflow(loaded)
    first = modal.propose_for_part(loaded, workflow, PART, as_of=LATEST, recorded_at=T0)
    second = modal.propose_for_part(loaded, workflow, PART, as_of=LATEST)
    assert [c["assertion_id"] for c in first["candidates"]] == [c["assertion_id"] for c in second["candidates"]]
    assert loaded.con.execute("SELECT COUNT(*) FROM assertions").fetchone()[0] == len(first["candidates"])


def test_generator_abstains_on_sections_that_are_not_present(loaded):
    report = modal.propose_for_part(loaded, ReviewWorkflow(loaded), PART, as_of=LATEST)
    assert report["skipped"]["section_not_present"] == ["/us/cfr/t99/s900.5"]
    assert not any(c["provision_id"] == "/us/cfr/t99/s900.5" for c in report["candidates"])
    early = modal.propose_for_part(loaded, ReviewWorkflow(loaded), PART, as_of="2025-01-01")
    assert early["candidates"] == [] and len(early["skipped"]["section_not_present"]) == 6


def test_the_generator_cannot_review_its_own_candidates(loaded):
    workflow = ReviewWorkflow(loaded)
    aid = modal.propose_for_part(loaded, workflow, PART, as_of=LATEST)["candidates"][0]["assertion_id"]
    with pytest.raises(ReviewError, match="separation of duties"):
        workflow.transition(aid, "reviewed", actor=modal.CREATED_BY, role="reviewer")
    with pytest.raises(ReviewError, match="not allowed"):
        workflow.transition(aid, "approved", actor="approver:b", role="approver")


# -- review packet and decisions on the command line --------------------------
@pytest.fixture
def workdir(tmp_path):
    """A working directory holding the synthetic corpus built through the fake eCFR."""
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        corpus.build(client(FakeEcfr()), RawStore(tmp_path / "raw"), store, 99, "900")
    return tmp_path


def run_cli(workdir, *args):
    return main(["--workdir", str(workdir), *args])


def test_packet_lists_evidence_and_the_commands_to_decide(workdir, capsys):
    assert run_cli(workdir, "extract-candidates", "--title", "99", "--part", "900") == 0
    out = workdir / "packet.md"
    assert run_cli(workdir, "review-packet", "--out", str(out), "--part", PART) == 0
    text = out.read_text()
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        queue = ReviewWorkflow(store).queue()
        assert packet.render(store, ReviewWorkflow(store), part_id="/us/cfr/t98/pt1").count("## asrt_") == 0
    assert text.count("## asrt_") == len(queue) > 0
    assert all(item["id"] in text and item["quote"].split("\n")[0] in text for item in queue)
    assert f"--workdir {workdir} decide" in text and "not effective dates" in text


def test_decide_enforces_the_workflow(workdir, capsys):
    run_cli(workdir, "extract-candidates", "--title", "99", "--part", "900")
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        aid = ReviewWorkflow(store).queue()[0]["id"]
    capsys.readouterr()
    assert run_cli(workdir, "decide", aid, "--to", "approved", "--actor", "b", "--role", "approver") == 1
    assert run_cli(workdir, "decide", aid, "--to", "reviewed", "--actor", modal.CREATED_BY, "--role", "reviewer") == 1
    assert run_cli(workdir, "decide", aid, "--to", "rejected", "--actor", "a", "--role", "reviewer") == 1   # no reason
    assert run_cli(workdir, "decide", "asrt_missing", "--to", "reviewed", "--actor", "a", "--role", "reviewer") == 1
    assert run_cli(workdir, "decide", aid, "--to", "reviewed", "--actor", "a", "--role", "reviewer") == 0
    assert run_cli(workdir, "decide", aid, "--to", "approved", "--actor", "b", "--role", "approver") == 0
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        assert [a["id"] for a in workflow.approved()] == [aid]
        assert [e["to_status"] for e in workflow.history(aid)] == ["candidate", "reviewed", "approved"]


# -- lexical search ------------------------------------------------------------
@pytest.fixture
def index(loaded, tmp_path):
    path = tmp_path / "search.sqlite"
    report = search.build(loaded, path)
    assert report["versions_indexed"] == loaded.con.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0]
    return path


def test_search_returns_latest_versions_by_default(index, loaded):
    result = search.search(index, "quality records")
    assert result["hits"] and all(h["shown_by_latest_snapshot"] for h in result["hits"])
    assert result["hits"][0]["provision_id"] == "/us/cfr/t99/s900.3" and "[" in result["hits"][0]["snippet"]
    assert "not effective dates" in result["note"]
    every = search.search(index, "quality records", all_versions=True, limit=50)
    old = [h for h in every["hits"] if not h["shown_by_latest_snapshot"]]
    assert old and len(every["hits"]) > len(result["hits"])
    assert all(h["first_observed"] <= h["last_observed"] for h in every["hits"])


def test_search_treats_the_query_as_plain_words(index):
    assert search.search(index, 'quality OR "records')["hits"]              # no operator, no syntax error
    assert search.search(index, "quality NEAR(") ["hits"] == []            # 'NEAR' is just a word that is absent
    assert search.search(index, "zzzunknownword")["hits"] == []
    assert search.search(index, "quality", part_id="/us/cfr/t98/pt1")["hits"] == []
    for bad in ("", "   ", "!!!"):
        with pytest.raises(search.SearchError):
            search.search(index, bad)
    with pytest.raises(search.SearchError):
        search.search(index, "quality", limit=0)


def test_search_index_is_a_rebuildable_projection(index, loaded, tmp_path):
    before = search.search(index, "widget", all_versions=True, limit=50)
    index.unlink()
    with pytest.raises(search.SearchError, match="build it first"):
        search.search(index, "widget")
    search.build(loaded, index)
    assert search.search(index, "widget", all_versions=True, limit=50) == before


# -- property-graph export -----------------------------------------------------
def read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_graph_export_keeps_approved_and_unapproved_apart(tmp_path):
    report = pilot.run(tmp_path / "pilot", validate=False)
    with CanonicalStore(tmp_path / "pilot" / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        result = property_graph.export(store, workflow, tmp_path / "graph")
        approved = {a["id"] for a in workflow.approved()}
        everything = {r[0] for r in store.con.execute("SELECT id FROM assertions")}
    assert approved == set(report["approved"]) and approved and everything - approved
    nodes, others = read_csv(tmp_path / "graph" / "nodes.csv"), read_csv(tmp_path / "graph" / "unapproved_nodes.csv")
    assert {n["id"] for n in nodes if n["label"] == "Assertion"} == approved
    assert {n["id"] for n in others} == everything - approved
    assert all(json.loads(n["properties"])["status"] == "approved" for n in nodes if n["label"] == "Assertion")
    assert all(json.loads(n["properties"])["status"] != "approved" for n in others)
    assert result["dangling_references"] == [] and result["approved_assertions"] == len(approved)
    edges = read_csv(tmp_path / "graph" / "edges.csv")
    assert not {e["source"] for e in edges} & (everything - approved)
    versions = [e for e in edges if e["type"] == "HAS_VERSION"]
    assert versions and all("not effective dates" in e["properties"] for e in versions)


def test_graph_export_is_deterministic_and_includes_change_events(workdir, tmp_path):
    with CanonicalStore(workdir / "canonical.sqlite") as store:
        property_graph.export(store, ReviewWorkflow(store), tmp_path / "a")
        property_graph.export(store, ReviewWorkflow(store), tmp_path / "b")
        events = store.con.execute("SELECT COUNT(*) FROM change_events").fetchone()[0]
    for name in ("nodes.csv", "edges.csv", "unapproved_nodes.csv", "unapproved_edges.csv"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    nodes = read_csv(tmp_path / "a" / "nodes.csv")
    assert sum(n["label"] == "ChangeEvent" for n in nodes) == events == 10
    assert {n["label"] for n in nodes} == {"Part", "Section", "ProvisionVersion", "ChangeEvent"}
    ids_seen = {n["id"] for n in nodes}
    assert all(e["source"] in ids_seen and e["target"] in ids_seen for e in read_csv(tmp_path / "a" / "edges.csv"))


# -- rebuild from the raw store -------------------------------------------------
def test_store_can_be_rebuilt_from_raw_artifacts(workdir, tmp_path):
    raw = RawStore(workdir / "raw")
    with CanonicalStore(workdir / "canonical.sqlite") as original, CanonicalStore(tmp_path / "again.sqlite") as again:
        result = corpus.rebuild_from_raw(raw, again)
        assert result["problems"] == [] and result["snapshots"] == 5 and result["change_logs"] == 1
        assert corpus.manifest(raw, again, 99, "900") == corpus.manifest(raw, original, 99, "900")
        for table in ("provisions", "provision_versions", "observations", "change_events"):
            count = "SELECT COUNT(*) FROM " + table
            assert again.con.execute(count).fetchone() == original.con.execute(count).fetchone()
        assert corpus.rebuild_from_raw(raw, again)["new_versions"] == 0       # replay changes nothing
        assert again.con.execute("SELECT COUNT(*) FROM assertions").fetchone()[0] == 0


# -- read-only API ----------------------------------------------------------------
@pytest.fixture
def served(tmp_path):
    """The pilot workdir (approved and unapproved assertions) plus a search index."""
    pilot.run(tmp_path, validate=False)
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        search.build(store, tmp_path / "search.sqlite")
    return tmp_path


def test_api_serves_observations_with_their_caveats(served):
    state = api.handle(served, "/v1/provision", {"id": ["/us/cfr/t99/s900.3"], "as_of": ["2026-04-10"]})
    assert state["state"] == "present" and state["observed_snapshot_date"] == "2026-03-01" and state["caveats"]
    current = api.handle(served, "/v1/provision", {"id": ["/us/cfr/t99/s900.3"]})
    assert current["observed_snapshot_date"] == LATEST and any("stale" in c for c in current["caveats"])
    assert len(api.handle(served, "/v1/history", {"id": ["/us/cfr/t99/s900.3"]})) >= 2
    assert api.handle(served, "/v1/diff", {"from": ["2026-01-15"], "to": ["2026-03-01"], "part": [PART]})["removed"]
    assert len(api.handle(served, "/v1/provisions", {"part": [PART]})) == 7
    assert api.handle(served, "/v1/search", {"q": ["quality records"]})["hits"]
    assert api.handle(served, "/v1/changes", {"part": [PART]}) == []


def test_api_serves_approved_assertions_only(served):
    with CanonicalStore(served / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        approved, queued = {a["id"] for a in workflow.approved()}, {a["id"] for a in workflow.queue()}
    assert approved and queued
    served_ids = {a["id"] for a in api.handle(served, "/v1/assertions/approved", {})}
    assert served_ids == approved and not served_ids & queued
    for path in ("/v1/assertions", "/v1/assertions/queue", "/v1/queue", "/v1/assertions/candidate"):
        with pytest.raises(api.ApiError) as err:
            api.handle(served, path, {})
        assert err.value.status == 404


@pytest.mark.parametrize("path,params,status", [
    ("/v1/provision", {}, 400), ("/v1/provision", {"id": ["/us/cfr/t99/s999.9"]}, 404),
    ("/v1/provision", {"id": ["/us/cfr/t99/s900.3"], "as_of": ["yesterday"]}, 400),
    ("/v1/provision", {"id": ["a", "b"]}, 400), ("/v1/history", {"id": ["nope"]}, 404),
    ("/v1/diff", {"from": ["2026-01-15"]}, 400), ("/v1/search", {"q": ["!!!"]}, 400),
    ("/v1/search", {"q": ["quality"], "limit": ["many"]}, 400), ("/v1/changes", {}, 400), ("/nothing", {}, 404)])
def test_api_rejects_bad_requests(served, path, params, status):
    with pytest.raises(api.ApiError) as err:
        api.handle(served, path, params)
    assert err.value.status == status


def test_api_without_a_store_reports_unavailable(tmp_path):
    assert api.handle(tmp_path, "/health", {}) == {"status": "ok"}
    with pytest.raises(api.ApiError) as err:
        api.handle(tmp_path, "/v1/provisions", {})
    assert err.value.status == 503 and not (tmp_path / "canonical.sqlite").exists()


def test_api_over_http_is_get_only_and_carries_the_disclaimer(served):
    server = api.serve(served, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "/v1/provision?id=/us/cfr/t99/s900.3&as_of=2026-04-10", timeout=10) as response:
            body = json.loads(response.read())
            assert response.status == 200 and response.headers["Content-Type"].startswith("application/json")
        assert body["data"]["state"] == "present" and "not legal advice" in body["disclaimer"]
        with pytest.raises(urllib.error.HTTPError) as missing:
            opener.open(base + "/v1/assertions/queue", timeout=10)
        assert missing.value.code == 404 and "disclaimer" in json.loads(missing.value.read())
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            request = urllib.request.Request(base + "/v1/provisions", data=b"{}" if method != "DELETE" else None,
                                             method=method)
            with pytest.raises(urllib.error.HTTPError) as refused:
                opener.open(request, timeout=10)
            assert refused.value.code == 405 and refused.value.headers["Allow"] == "GET"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_cli_search_and_graph_commands(workdir, capsys):
    assert run_cli(workdir, "search", "widget") == 1                      # no index yet
    assert run_cli(workdir, "build-search") == 0
    capsys.readouterr()
    assert run_cli(workdir, "search", "quality records", "--part", PART) == 0
    assert json.loads(capsys.readouterr().out)["hits"]
    assert run_cli(workdir, "export-graph") == 0 and (workdir / "graph" / "nodes.csv").exists()
    assert run_cli(workdir, "rebuild-store") == 0


@pytest.mark.parametrize("path", sorted((pilot.ROOT / "data" / "corpus").glob("*.candidates.json")), ids=lambda p: p.name)
def test_committed_candidate_summaries_carry_no_text_and_no_approval(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["method"] == modal.METHOD and report["counts"]["candidates"] == len(report["candidates"])   # none is possible: 29 CFR 1607
    assert all(c["status"] == "candidate" and set(c) == {
        "assertion_id", "provision_id", "paragraph", "predicate", "kind", "trigger", "provision_version_id", "span",
        "status"} for c in report["candidates"])
    assert "Not verified duties" in report["note"]
