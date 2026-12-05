"""One-command onboarding of a part, and the summary of committed records.

Synthetic "Title 99" data and fake transports only; no network.
"""
import json
import time

import pytest

from conftest import PART, ROOT
from regkg import onboard
from regkg.__main__ import main
from regkg.ingest.http import HttpClient
from regkg.review import ReviewWorkflow
from test_corpus_reconcile import CHANGE_1, FakeEcfr, client
from test_federal_register import FakeApi

FILES = {"manifest", "links", "candidates", "retrieval_baseline"}


def fr_docs():
    def doc(number, kind, published, effective=None, action="Final rule.", docket="Docket No. SYN-1"):
        return {"document_number": number, "type": kind, "title": "Synthetic Widgets", "publication_date": published,
                "effective_on": effective, "action": action, "cfr_references": [{"title": 99, "part": 900}],
                "docket_ids": [docket], "regulation_id_numbers": [], "citation": None, "correction_of": None,
                "corrections": [], "start_page": None, "end_page": None}
    return [doc("2026-00010", "Rule", "2026-01-20", effective=CHANGE_1),
            doc("2026-00020", "Rule", "2026-02-10", action="Final rule; correction."),
            doc("2026-00030", "Proposed Rule", "2026-04-01", action="Proposed rule.", docket="Docket No. SYN-2")]


def comparable(path):
    """File content without retrieval times: the change log is fetched afresh on every run, which is a new event."""
    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k != "retrieved_at"}
        return [strip(v) for v in value] if isinstance(value, list) else value
    return strip(json.load(open(path)))


def run(tmp_path, raw, store, ecfr_api=None, fr_api=None):
    return onboard.add_part(tmp_path, raw, store, 99, "900", out_dir=tmp_path / "out",
                            ecfr_client=client(ecfr_api or FakeEcfr()),
                            fr_client=HttpClient(fr_api or FakeApi(fr_docs()), min_interval=0, sleep=lambda s: None),
                            stage_until="2026-12-03")


def test_one_call_runs_every_stage_and_everything_stays_unreviewed(tmp_path, raw, store):
    report = run(tmp_path, raw, store)
    assert report["complete"] and report["stopped_at"] is None and set(report["files"]) == FILES
    assert report["corpus"]["complete"] and report["federal_register"]["completeness"] == "complete"
    assert report["federal_register"]["staged_documents"] == 3 and report["federal_register"]["proposed_rules_staged"] == 1
    assert report["links"]["rules_with_later_documents"] == 1 and report["links"]["log_disagrees_with_text"] == []
    assert report["candidates"]["candidates"] > 0 and report["retrieval_baseline"]["cases"] > 0
    out = tmp_path / "out"
    manifest = json.loads((out / "us-cfr-t99-pt900.manifest.json").read_text())
    links = json.loads((out / "us-cfr-t99-pt900.links.json").read_text())
    assert manifest["corpus_id"] == PART and links["review_status"] == "staged"
    assert [p["document_number"] for p in links["proposed_rules_naming_the_part"]] == ["2026-00030"]
    assert all("selected" not in p for p in links["proposals"])
    baseline = json.loads((out / "us-cfr-t99-pt900.retrieval-baseline.json").read_text())
    assert baseline["index"]["parts"] == [PART] and baseline["index"]["versions"] > 0   # a score is tied to its index
    workflow = ReviewWorkflow(store)
    assert workflow.approved() == [] and {a["status"] for a in workflow.queue()} == {"candidate"}
    for name in FILES - {"links"}:                                   # committed records carry no provision text
        body = json.dumps(json.loads(open(report["files"][name]).read()))
        assert '"text":' not in body and '"quote":' not in body


def test_running_it_again_fetches_nothing_and_writes_the_same_files(tmp_path, raw, store):
    ecfr_api, fr_api = FakeEcfr(), FakeApi(fr_docs())
    first = run(tmp_path, raw, store, ecfr_api, fr_api)
    before = {name: comparable(path) for name, path in first["files"].items()}
    snapshot_calls = sum("/full/" in url for url in ecfr_api.calls)
    pending = len(ReviewWorkflow(store).queue())
    second = run(tmp_path, raw, store, ecfr_api, fr_api)
    assert second["complete"] and second["corpus"]["fetched"] == 0
    assert sum("/full/" in url for url in ecfr_api.calls) == snapshot_calls
    time.sleep(1.1)                                                   # so a new retrieval gets a later timestamp
    third = run(tmp_path, raw, store, ecfr_api, fr_api)
    assert {name: comparable(path) for name, path in third["files"].items()} == before
    assert json.load(open(third["files"]["manifest"]))["change_log"]["retrieved_at"] >= \
        json.load(open(second["files"]["manifest"]))["change_log"]["retrieved_at"]
    assert len(ReviewWorkflow(store).queue()) == pending              # no duplicate candidates


def test_an_incomplete_corpus_stops_the_run_before_anything_is_derived(tmp_path, raw, store):
    api = FakeEcfr()
    blocked = "https://www.ecfr.gov/api/versioner/v1/full/2026-03-01/title-99.xml?part=900"
    api.status[blocked] = 403
    fr_api = FakeApi(fr_docs())
    report = run(tmp_path, raw, store, api, fr_api)
    assert blocked in api.calls                                       # the URL the tool really asks for
    assert not report["complete"] and report["stopped_at"] == "corpus" and report["files"] == {}
    assert fr_api.calls == [] and not (tmp_path / "out").exists()
    assert ReviewWorkflow(store).queue() == []
    del api.status[blocked]
    assert run(tmp_path, raw, store, api, fr_api)["complete"]         # re-running resumes


def test_an_incomplete_staging_run_stops_before_link_proposals(tmp_path, raw, store):
    report = run(tmp_path, raw, store, fr_api=FakeApi(fr_docs(), facet_total=5))    # the API's own count says 5
    assert not report["complete"] and report["stopped_at"] == "federal_register"
    assert set(report["files"]) == {"manifest"} and report["federal_register"]["problems"]
    assert ReviewWorkflow(store).queue() == []


def test_commands_need_live_and_status_reads_committed_files(tmp_path, capsys):
    assert main(["--workdir", str(tmp_path / "w"), "add-part", "--title", "99", "--part", "900",
                 "--out", str(tmp_path / "out")]) == 2
    assert "--live" in capsys.readouterr().err and not (tmp_path / "out").exists()
    assert main(["corpus-status", "--dir", str(ROOT / "data" / "corpus")]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["review_status"] == "staged" and status["totals"]["parts"] == len(status["parts"]) >= 3
    for part in status["parts"]:                # a part still being loaded lacks records; a missing count is never a guess
        assert part["sections"] > 0 and (part["candidates"] is None) == ("candidates" in part["missing_files"])
    assert sum(1 for part in status["parts"] if part["missing_files"] == []) >= 14
    assert status["totals"]["candidates"] == sum(p["candidates"] or 0 for p in status["parts"])


def test_status_reports_missing_records_instead_of_guessing(tmp_path, raw, store):
    report = run(tmp_path, raw, store)
    (tmp_path / "out" / "us-cfr-t99-pt900.candidates.json").unlink()
    (part,) = onboard.status(tmp_path / "out")["parts"]
    assert part["missing_files"] == ["candidates"] and part["candidates"] is None and part["changes"] == 2
    assert report["complete"]


def test_a_request_cap_stops_the_run_without_blaming_the_source_and_a_rerun_resumes(tmp_path, raw, store):
    from regkg.ingest.http import RequestBudgetExceeded
    api = FakeEcfr()
    capped = HttpClient(api, min_interval=0, sleep=lambda s: None, max_requests=2)
    fr = HttpClient(FakeApi(fr_docs()), min_interval=0, sleep=lambda s: None)
    report = onboard.add_part(tmp_path, raw, store, 99, "900", out_dir=tmp_path / "out", ecfr_client=capped, fr_client=fr,
                              stage_until="2026-12-03")
    assert not report["complete"] and report["stopped_at"] == "corpus" and report["files"] == {}
    assert report["network"]["ecfr"] == {"requests_sent": 2, "bytes_received": capped.bytes_received, "request_cap": 2}
    assert capped.bytes_received > 0 and len(capped.log) == 2 and len(report["corpus"]["failed"]) == 1
    assert "request budget of 2 reached" in report["corpus"]["failed"][0]["error"]
    assert not [r for r in raw.manifest() if "budget" in (r.get("error") or "")]   # our cap is not a source failure
    with pytest.raises(RequestBudgetExceeded):
        capped.get("fixture://anything")
    assert capped.requests_sent == 2                                        # nothing more was sent

    again = run(tmp_path, raw, store, ecfr_api=api)
    assert again["complete"] and again["network"]["ecfr"]["request_cap"] is None
    assert again["network"]["federal_register"]["requests_sent"] > 0
