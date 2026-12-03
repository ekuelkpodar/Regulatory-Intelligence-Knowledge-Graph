"""Cross-references, cited retrieval with abstention, retrieval evaluation, and change impact.

Synthetic "Title 99" data only; no network.
"""
import csv
import json

import pytest

from conftest import PART, T0
from regkg import citations, impact, retrieval, search
from regkg.__main__ import main
from regkg.extract import modal
from regkg.graph import property_graph
from regkg.review import ReviewWorkflow
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore
from regkg import corpus
from test_corpus_reconcile import FakeEcfr, client

S = "/us/cfr/t99/s900."


# -- cross-references -----------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("described in § 900.3) to us.", [(S + "3", [], False)]),
    ("under §§ 900.1, 900.2, and 900.4;", [(S + "1", [], False), (S + "2", [], False), (S + "4", [], False)]),
    ("see § 900.3(b)(2) of this chapter", [(S + "3", ["b", "2"], False)]),
    ("§§ 900.1 through 900.4 apply", [(S + "1", [], True), (S + "4", [], True)]),
    ("§ 900.2(b) and § 900.6.", [(S + "2", ["b"], False), (S + "6", [], False)]),
    ("part 901 of this chapter", [("/us/cfr/t99/pt901", [], False)]),
    ("parts 901, 902, and 905", [("/us/cfr/t99/pt901", [], False), ("/us/cfr/t99/pt902", [], False),
                                 ("/us/cfr/t99/pt905", [], False)]),
    ("12 CFR 30.4(a) and 12 CFR part 7", [("/us/cfr/t12/s30.4", ["a"], False), ("/us/cfr/t12/pt7", [], False)]),
    ("42 U.S.C. 216, 79 FR 8846, and 10 work days", []),
    ("this part and subpart C of this part", []),
    ("in part because of 3 reports", []),
])
def test_references_are_extracted_in_standard_forms_only(text, expected):
    found = citations.extract(text, 99)
    assert [(r["target_id"], r["paragraph_path"], r["part_of_range"]) for r in found] == expected
    assert all(text[r["start"]:r["end"]] == r["raw"] for r in found)


def test_bare_section_signs_use_the_citing_title_and_explicit_cites_do_not():
    bare, explicit = citations.extract("§ 5.1 and 40 CFR 60.2", 21)
    assert (bare["target_id"], bare["basis"]) == ("/us/cfr/t21/s5.1", "same_title_convention")
    assert (explicit["target_id"], explicit["basis"]) == ("/us/cfr/t40/s60.2", "explicit_title")


def test_version_references_exclude_self_and_say_what_is_in_the_corpus(loaded):
    edges = citations.edges(loaded)
    assert edges and all(e["version_id"].split("@")[0] != e["target_id"] for e in edges)
    assert all(isinstance(e["in_corpus"], bool) and e["mentions"] >= 1 for e in edges)
    latest_versions = {loaded.as_of(S + n, "2026-06-01")["version"]["id"] for n in "12346"}
    assert {e["version_id"] for e in edges} <= latest_versions
    assert len(citations.edges(loaded, latest_only=False)) >= len(edges)


# -- retrieval with citations and abstention -----------------------------------------
@pytest.fixture
def index(loaded, tmp_path):
    path = tmp_path / "search.sqlite"
    assert search.build(loaded, path)["paragraphs_indexed"] > 0
    return path


def test_evidence_is_verbatim_and_fully_cited(index, loaded):
    result = retrieval.retrieve(index, loaded, "What quality records must a manufacturer keep?")
    assert not result["abstained"] and result["answer"] is None and result["evidence"]
    for e in result["evidence"]:
        version = loaded.get_version(e["version_id"])
        assert version["text"][e["char_start"]:e["char_end"]] == e["quote"]
        assert e["citation"].startswith("99 CFR 900.") and e["first_observed"] <= e["last_observed"]
        assert loaded.as_of(e["provision_id"], "2026-06-01")["version"]["id"] == e["version_id"]   # latest text only
    assert result["evidence"][0]["provision_id"] == S + "3" and "not effective dates" in result["note"]


def test_retrieval_abstains_when_evidence_is_missing_or_thin(index, loaded):
    nothing = retrieval.retrieve(index, loaded, "cryptocurrency taxation thresholds")
    assert nothing["abstained"] and nothing["evidence"] == [] and "no ingested passage" in nothing["reason"]
    thin = retrieval.retrieve(index, loaded, "manufacturer cryptocurrency taxation thresholds offshore")
    assert thin["abstained"] and thin["evidence"] == [] and "insufficient" in thin["reason"] and thin["weak_evidence"]
    empty = retrieval.retrieve(index, loaded, "what is it?")
    assert empty["abstained"] and "no content words" in empty["reason"]
    other_part = retrieval.retrieve(index, loaded, "quality records", part_id="/us/cfr/t98/pt1")
    assert other_part["abstained"]


def test_related_provisions_come_from_citations_in_the_evidence(index, loaded):
    result = retrieval.retrieve(index, loaded, "small-volume exception finished widgets calendar year", k=3)
    direct = {e["provision_id"] for e in result["evidence"]}
    assert all(r["provision_id"] not in direct and r["cited_by"] for r in result["related"])
    assert retrieval.retrieve(index, loaded, "small-volume exception finished widgets", expand=False)["related"] == []


def test_question_text_cannot_inject_search_syntax(index, loaded):
    for question in ('records" OR text:*', "records NEAR( quality", "records) AND (", "col:records -quality"):
        retrieval.retrieve(index, loaded, question)          # must not raise
    with pytest.raises(search.SearchError):
        retrieval.retrieve(index, loaded, "records", k=0)


def test_evaluation_reports_ranks_and_metrics(index, loaded):
    cases = [{"query": "quality records inspection results", "expected": [S + "3"]},
             {"query": "zebra migration patterns", "expected": [S + "1"]}]
    result = retrieval.evaluate(index, loaded, cases, part_id=PART)
    assert result["cases"] == 2 and result["per_case"][0]["rank"]["lexical"] == 1
    assert result["per_case"][1]["rank"] == {"lexical": None, "lexical_plus_citations": None}
    assert result["lexical"] == {"recall_at_1": 0.5, "recall_at_3": 0.5, "recall_at_5": 0.5, "mrr": 0.5, "not_found": 1}
    assert result["abstained_at_default_threshold"] == 1
    assert "query" not in json.dumps(result["per_case"])


def test_heading_cases_use_latest_headings_and_text_only_index(index, loaded):
    cases = retrieval.heading_cases(loaded, PART)
    assert {c["expected"][0] for c in cases} == {S + n for n in "12346"}
    assert all(not c["query"].startswith("§") for c in cases)
    result = retrieval.evaluate(index, loaded, cases, part_id=PART)
    assert 0 <= result["lexical"]["mrr"] <= 1 and result["cases"] == 5


# -- impact ------------------------------------------------------------------------
@pytest.fixture
def with_candidates(loaded):
    workflow = ReviewWorkflow(loaded)
    report = modal.propose_for_part(loaded, workflow, PART, as_of="2026-01-15", recorded_at=T0)
    assert report["candidates"]
    return loaded, workflow, report


def test_impact_lists_every_assertion_on_replaced_or_removed_text(with_candidates):
    store, workflow, generated = with_candidates
    gone = store.as_of(S + "5", "2026-01-15")["version"]       # no modal phrase in it, so add a claim by hand
    first = gone["paragraphs"][0]
    on_removed = workflow.propose(
        subject=S + "5", predicate="HAS_OBLIGATION", object="synthetic", created_by="curator:x", method="manual_fixture",
        provision_version_id=gone["id"], span=(first["char_start"], first["char_end"]),
        quote=gone["text"][first["char_start"]:first["char_end"]], source_legal_status="codified", recorded_at=T0)
    report = impact.assess(store, workflow, PART, "2026-01-15", "2026-03-01")
    assert report["status"] == "draft_requires_human_review"
    assert report["sections"]["removed"] == [S + "5"] and report["sections"]["added"] == [S + "6"]
    changed = {c["provision_id"] for c in report["sections"]["changed"]}
    assert changed == {S + "1", S + "3"}
    touched = changed | {S + "5"}
    expected = {c["assertion_id"] for c in generated["candidates"] if c["provision_id"] in touched} | {on_removed}
    assert {a["assertion_id"] for a in report["affected_assertions"]} == expected and expected
    assert all(a["needs_re_review"] for a in report["affected_assertions"])
    effects = {a["paragraph_effect"] for a in report["affected_assertions"]}
    assert effects <= {"paragraph_text_changed", "paragraph_removed", "paragraph_text_identical_in_new_version",
                       "section_removed"}
    assert [a["paragraph_effect"] for a in report["affected_assertions"] if a["assertion_id"] == on_removed] == [
        "section_removed"]
    assert report["counts"]["affected_assertions"] == len(expected)
    assert report["counts"]["affected_approved_assertions"] == 0


def test_identical_paragraphs_are_still_flagged_for_re_review(with_candidates):
    store, workflow, _ = with_candidates
    report = impact.assess(store, workflow, PART, "2026-01-15", "2026-03-01")
    for a in report["affected_assertions"]:
        if a["paragraph_effect"] == "paragraph_text_identical_in_new_version":
            item = workflow.get(a["assertion_id"])
            new = store.as_of(a["provision_id"], "2026-03-01")["version"]
            assert item["quote"] in new["text"] and a["needs_re_review"]


def test_impact_counts_approved_assertions_and_changes_nothing(with_candidates):
    store, workflow, generated = with_candidates
    aid = next(c["assertion_id"] for c in generated["candidates"] if c["provision_id"] == S + "3")
    workflow.transition(aid, "reviewed", actor="reviewer:a", role="reviewer", at=T0)
    workflow.transition(aid, "approved", actor="approver:b", role="approver", at=T0)
    before = store.con.execute("SELECT COUNT(*) FROM review_events").fetchone()[0]
    report = impact.assess(store, workflow, PART, "2026-01-15", "2026-03-01")
    assert report["counts"]["affected_approved_assertions"] == 1
    assert workflow.status(aid) == "approved"                 # reporting never changes review state
    assert store.con.execute("SELECT COUNT(*) FROM review_events").fetchone()[0] == before
    assert [a["id"] for a in workflow.approved(as_of="2026-03-01") if a["stale_grounding"]] == [aid]
    # the June fixture restores the January text of this section, so the grounding is current again
    assert [a["id"] for a in workflow.approved() if a["stale_grounding"]] == []


def test_no_change_means_no_impact_and_unknown_dates_are_reported(with_candidates):
    store, workflow, _ = with_candidates
    same = impact.assess(store, workflow, PART, "2026-03-01", "2026-03-01")
    assert same["counts"]["affected_assertions"] == 0 and same["sections"]["changed"] == []
    early = impact.assess(store, workflow, PART, "2025-01-01", "2026-01-15")
    assert early["sections"]["unknown"] and early["counts"]["affected_assertions"] == 0


@pytest.fixture
def workdir(tmp_path):
    with CanonicalStore(tmp_path / "canonical.sqlite") as store:
        corpus.build(client(FakeEcfr()), RawStore(tmp_path / "raw"), store, 99, "900")
    return tmp_path


def test_impact_and_digest_use_change_events_and_stay_unreviewed(workdir, capsys):
    run = lambda *a: main(["--workdir", str(workdir), *a])   # noqa: E731
    assert run("extract-candidates", "--title", "99", "--part", "900", "--as-of", "2026-02-28") == 0
    out = workdir / "impact.json"
    assert run("impact", "--part", PART, "--from", "2026-02-28", "--to", "2026-03-01", "--out", str(out)) == 0
    report = json.loads(out.read_text())
    assert report["change_events"] == {"rows": 4, "amendment_dates": ["2026-03-01"]}
    assert report["counts"]["affected_assertions"] > 0 and "no legal conclusion" in report["note"]
    assert not any(key in out.read_text() for key in ('"quote"', '"text"'))
    digest = workdir / "digest.md"
    assert run("digest", "--part", PART, "--out", str(digest)) == 0
    text = digest.read_text()
    assert "## 2026-03-01" in text and "log and text agree" in text and "Not comparable" in text
    assert "not legal effective dates" in text and "Unreviewed" in text


def test_cli_retrieve_benchmark_and_cross_references(workdir, capsys, tmp_path):
    run = lambda *a: main(["--workdir", str(workdir), *a])   # noqa: E731
    assert run("retrieve", "quality records") == 1                       # no index yet
    assert run("build-search") == 0
    capsys.readouterr()
    assert run("retrieve", "What quality records must a manufacturer keep?", "--part", PART) == 0
    assert json.loads(capsys.readouterr().out)["abstained"] is False
    out = tmp_path / "bench.json"
    assert run("benchmark", "--part", PART, "--out", str(out)) == 0
    saved = json.loads(out.read_text())
    assert saved["benchmark"] == "heading_to_text" and "not a relevance judgement" in saved["note"]
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps([{"query": "quality records", "expected": [S + "3"]}]))
    assert run("benchmark", "--cases", str(cases)) == 0
    assert run("benchmark") == 2 and run("benchmark", "--part", PART, "--cases", str(cases)) == 2
    capsys.readouterr()
    assert run("cross-references", S + "1") == 0
    assert isinstance(json.loads(capsys.readouterr().out), list)
    assert run("cross-references", "/us/cfr/t99/s999.9") == 1


# -- graph: cross-reference edges and loader-safe CSV -----------------------------------
def test_graph_has_cites_edges_only_to_known_provisions(loaded, tmp_path):
    result = property_graph.export(loaded, ReviewWorkflow(loaded), tmp_path)
    with (tmp_path / "edges.csv").open(encoding="utf-8", newline="") as handle:
        edges = [e for e in csv.DictReader(handle) if e["type"] == "CITES"]
    with (tmp_path / "nodes.csv").open(encoding="utf-8", newline="") as handle:
        nodes = {n["id"] for n in csv.DictReader(handle)}
    assert len(edges) == result["cites_edges"] > 0
    assert all(e["source"] in nodes and e["target"] in nodes for e in edges)
    assert result["dangling_references"] == [] and result["citations_to_provisions_outside_the_corpus"] >= 0


def test_properties_column_has_no_backslash_quote_for_the_neo4j_loader(with_candidates, tmp_path):
    store, workflow, _ = with_candidates
    tricky = property_graph._props(a='say "hi" \\ there\nnext', nested={"k": 'q"'})
    assert '\\"' not in tricky and "\\\\" not in tricky
    assert json.loads(tricky) == {"a": 'say "hi" \\ there\nnext', "nested": {"k": 'q"'}}
    property_graph.export(store, workflow, tmp_path)
    for name in ("nodes.csv", "edges.csv", "unapproved_nodes.csv", "unapproved_edges.csv"):
        body = (tmp_path / name).read_text(encoding="utf-8")
        assert '\\"' not in body and "\\\\" not in body
    with (tmp_path / "unapproved_nodes.csv").open(encoding="utf-8", newline="") as handle:
        objects = [json.loads(n["properties"])["object"] for n in csv.DictReader(handle)]
    assert objects and all(isinstance(o, dict) and "kind" in o for o in objects)     # nested, not double-encoded


def test_committed_measurements_carry_no_text():
    from conftest import ROOT
    for path in sorted((ROOT / "data" / "corpus").glob("*.retrieval-baseline.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["benchmark"] == "heading_to_text" and saved["cases"] == len(saved["per_case"]) > 0
        assert all(set(c) == {"expected", "rank"} for c in saved["per_case"])
    for path in sorted((ROOT / "data" / "corpus").glob("*.impact-*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved["status"] == "draft_requires_human_review"
        assert all(a["needs_re_review"] for a in saved["affected_assertions"])
        assert not any(key in path.read_text(encoding="utf-8") for key in ('"quote"', '"text"', '"heading"'))


def test_self_references_and_targets_outside_the_corpus(raw, store, tmp_path):
    from conftest import fixture_bytes
    from regkg.ingest import ecfr
    anchor = b"<P>As used in this part:</P>"
    data = fixture_bytes("title-99_2026-01-15.xml")
    assert data.count(anchor) == 1
    data = data.replace(anchor, b"<P>As used in this part (see \xc2\xa7 900.2, \xc2\xa7 900.3 and part 950 of this chapter):</P>")
    assert ecfr.normalize(data, raw=raw, store=store, snapshot_date="2026-01-15", snapshot_basis="fixture_declared",
                          source_url="fixture://refs")["status"] == "ingested"
    version = store.as_of(S + "2", "2026-01-15")["version"]["id"]
    refs = {r["target_id"]: r["in_corpus"] for r in citations.for_version(store, version)}
    assert refs == {S + "3": True, "/us/cfr/t99/pt950": False}          # § 900.2 citing itself is dropped
    result = property_graph.export(store, ReviewWorkflow(store), tmp_path)
    with (tmp_path / "edges.csv").open(encoding="utf-8", newline="") as handle:
        cites = [(e["source"], e["target"]) for e in csv.DictReader(handle) if e["type"] == "CITES"]
    assert (version, S + "3") in cites and not any(t == "/us/cfr/t99/pt950" for _s, t in cites)
    assert result["citations_to_provisions_outside_the_corpus"] >= 1 and result["dangling_references"] == []
