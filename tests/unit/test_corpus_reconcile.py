"""Corpus manifest and reconciliation steps 2-4, on synthetic data and a fake transport."""
import json
import sqlite3
import urllib.parse

import pytest

from conftest import PART, ROOT, fixture_bytes
from regkg import corpus, reconcile
from regkg.__main__ import main
from regkg.ingest import ecfr
from regkg.ingest.http import HttpClient

LOG_START, CHANGE_1, CHANGE_2 = "2026-01-15", "2026-03-01", "2026-06-01"


def log_rows():
    def row(identifier, amended, issued=None, **kw):
        return {"identifier": identifier, "part": "900", "title": "99", "type": "section", "subpart": "A",
                "name": f"§ {identifier}   Synthetic.", "amendment_date": amended, "date": amended,
                "issue_date": issued or amended, "substantive": True, "removed": False, **kw}
    rows = [row(f"900.{n}", LOG_START) for n in range(1, 6)]
    rows += [row("900.1", CHANGE_1), row("900.3", CHANGE_1), row("900.5", CHANGE_1, removed=True),
             row("900.6", CHANGE_1),
             row("900.3", CHANGE_2, issued="2026-06-09", substantive=False)]
    return rows


class FakeEcfr:
    """Serves the synthetic Title 99 fixtures by date. Never touches the network."""

    def __init__(self, rows=None):
        self.rows, self.calls, self.status = rows if rows is not None else log_rows(), [], {}
        self.titles = {"titles": [{"number": 98, "up_to_date_as_of": "2026-01-01"}, {"number": 99, "up_to_date_as_of": "2026-06-20"}]}

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        if url in self.status:
            return self.status[url], {}, b""
        if url.endswith("/titles.json"):
            return 200, {"Content-Type": "application/json"}, json.dumps(self.titles).encode()
        if "/versions/" in url:
            return 200, {"Content-Type": "application/json"}, json.dumps({"content_versions": self.rows}).encode()
        day = urllib.parse.urlparse(url).path.split("/full/")[1].split("/")[0]
        served = [d for d in (LOG_START, CHANGE_1, CHANGE_2) if d <= day]
        if not served:
            return 404, {}, b""
        return 200, {"Content-Type": "application/xml"}, fixture_bytes(f"title-99_{served[-1]}.xml")


def client(api):
    return HttpClient(api, min_interval=0, sleep=lambda s: None, max_attempts=2)


@pytest.fixture
def built(raw, store):
    api = FakeEcfr()
    result = corpus.build(client(api), raw, store, 99, "900")
    return api, result


def staged(number, kind="Rule", published=None, effective=None, parts=("900",)):
    from regkg.ingest.federal_register import classify
    record = classify({"document_number": number, "type": kind, "publication_date": published,
                       "effective_on": effective, "action": "Final rule.",
                       "cfr_references": [{"title": 99, "part": p} for p in parts]})
    record["raw_artifact_sha256"] = "0" * 64
    return record


# -- step 2: change events ---------------------------------------------------
def test_change_log_rows_become_staged_change_events(built, store):
    events = reconcile.change_events(store, PART)
    assert len(events) == 10 and {e["review_status"] for e in events} == {"staged"}
    assert reconcile.amendment_dates(store, PART) == [LOG_START, CHANGE_1, CHANGE_2]
    removed = [e for e in events if e["removed"]]
    assert [e["provision_id"] for e in removed] == ["/us/cfr/t99/s900.5"]
    late = [e for e in events if e["issue_date"] != e["amendment_date"]]
    assert [(e["identifier"], e["issue_date"], e["substantive"]) for e in late] == [("900.3", "2026-06-09", 0)]


def test_change_events_are_idempotent_and_append_only(built, store):
    again = reconcile.record_change_events(store, log_rows(), title=99, part="900", artifact_sha256="f" * 64,
                                           source_id=ecfr.SOURCE_ID)
    assert again == {"part_id": PART, "rows": 10, "new_events": 0}
    for statement in ("UPDATE change_events SET amendment_date='2020-01-01'", "DELETE FROM change_events"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store.con.execute(statement)


def test_change_event_dates_are_not_promoted_to_effective_dates(built, store):
    assert store.con.execute("SELECT COUNT(*) FROM dated_facts").fetchone()[0] == 0
    assert all(entry["effective_date"] is None for entry in store.history("/us/cfr/t99/s900.2"))


@pytest.mark.parametrize("bad", [
    {"amendment_date": "March 2026"}, {"issue_date": None}, {"identifier": ""}, {"part": "901"}])
def test_malformed_change_log_is_rejected_whole(store, bad):
    rows = log_rows()
    rows[3] = {**rows[3], **bad}
    with pytest.raises(reconcile.ReconcileError):
        reconcile.record_change_events(store, rows, title=99, part="900", artifact_sha256="f" * 64, source_id="x")
    assert reconcile.change_events(store, PART) == []


def test_unknown_flags_stay_unknown_and_a_range_keeps_no_provision_while_an_appendix_is_named(store):
    rows = [{"identifier": "Appendix A to Part 900", "part": "900", "type": "appendix",
             "amendment_date": LOG_START, "issue_date": LOG_START},
            {"identifier": "900.20-900.30", "part": "900", "type": "section", "removed": True,
             "amendment_date": LOG_START, "issue_date": LOG_START}]
    reconcile.record_change_events(store, rows, title=99, part="900", artifact_sha256="f" * 64, source_id="x")
    appendix, section_range = sorted(reconcile.change_events(store, PART), key=lambda e: e["unit_type"])
    assert appendix["provision_id"] == "/us/cfr/t99/pt900/app/appendix-a-to-part-900"      # named, held or not
    assert appendix["substantive"] is None and appendix["removed"] is None
    assert section_range["provision_id"] is None and section_range["identifier"] == "900.20-900.30"


def test_unexpected_change_log_body_is_quarantined(raw, store):
    def api(url, headers, timeout):
        return 200, {}, b'{"error": "nope"}'
    with pytest.raises(ValueError, match="versions response"):
        corpus.build(client(api), raw, store, 99, "900")
    assert list((raw.root / "quarantine").glob("*.json")) and reconcile.change_events(store, PART) == []


# -- step 3: snapshots and the manifest --------------------------------------
def test_plan_is_each_amendment_date_and_the_day_before():
    assert corpus.plan(["2026-03-01", "2026-03-02", "2026-03-01"]) == [
        {"snapshot_date": "2026-02-28", "roles": ["day_before"]},
        {"snapshot_date": "2026-03-01", "roles": ["amendment_date", "day_before"]},
        {"snapshot_date": "2026-03-02", "roles": ["amendment_date"]}]


def test_build_fetches_the_plan_and_records_what_the_source_does_not_serve(built, raw, store):
    api, result = built
    assert result["complete"] and result["failed"] == []
    assert result["fetched"] == ["2026-01-15", "2026-02-28", "2026-03-01", "2026-05-31", "2026-06-01"]
    assert [u["snapshot_date"] for u in result["unavailable"]] == ["2026-01-14"]
    failures = [r for r in raw.manifest() if r["error"]]
    assert len(failures) == 1 and failures[0]["http_status"] == 404
    assert store.diff("2026-02-28", "2026-03-01", PART)["removed"][0]["provision_id"] == "/us/cfr/t99/s900.5"


def test_build_resumes_without_refetching(built, raw, store):
    api, _ = built
    before = len(api.calls)
    again = corpus.build(client(api), raw, store, 99, "900")
    assert again["fetched"] == [] and len(again["already_ingested"]) == 5
    assert len(api.calls) - before == 1          # only the change log: the 404 date is not requested again
    assert "not requested again" in again["unavailable"][0]["error"]
    corpus.build(client(api), raw, store, 99, "900", retry_unavailable=True)
    assert len(api.calls) - before == 3


def test_a_failed_snapshot_makes_the_build_incomplete(raw, store):
    api = FakeEcfr()
    api.status[ecfr.full_url(99, "2026-05-31", "900")] = 500
    result = corpus.build(client(api), raw, store, 99, "900")
    assert not result["complete"] and [f["snapshot_date"] for f in result["failed"]] == ["2026-05-31"]
    listed = corpus.manifest(raw, store, 99, "900")
    assert "2026-05-31" in [u["snapshot_date"] for u in listed["unavailable"]]
    api.status.clear()
    assert corpus.build(client(api), raw, store, 99, "900")["fetched"] == ["2026-05-31"]


def test_manifest_carries_hashes_and_dates_but_no_text(built, raw, store):
    listed = corpus.manifest(raw, store, 99, "900")
    assert listed["corpus_id"] == PART and listed["counts"]["snapshots"] == 5
    assert listed["counts"] == {"snapshots": 5, "unavailable": 1, "sections": 6, "appendices": 0, "section_versions": 8}
    assert listed["change_log"]["rows"] == 10 and raw.has(listed["change_log"]["artifact_sha256"])
    body = json.dumps(listed)
    for version in store.con.execute("SELECT text FROM provision_versions"):
        assert version[0][:60] not in body
    assert listed == corpus.manifest(raw, store, 99, "900")


def test_every_section_version_traces_to_a_manifest_line(built, raw, store):
    listed = corpus.manifest(raw, store, 99, "900")
    artifacts = {s["artifact_sha256"] for s in listed["snapshots"]}
    stored = {r[0] for r in store.con.execute("SELECT id FROM provision_versions")}
    assert {v["version_id"] for v in listed["section_versions"]} == stored
    assert all(v["artifacts"] and set(v["artifacts"]) <= artifacts for v in listed["section_versions"])
    assert corpus.verify(listed, raw, store) == {"corpus_id": PART, "ok": True, "problems": [],
                                                 "artifacts_checked": 3, "section_versions_checked": 8}


def old_log():
    """A change log that ends before the source's retrievable history: every planned date is a 404."""
    return [dict(row, amendment_date="2025-12-01", date="2025-12-01", issue_date="2025-12-01") for row in log_rows()[:5]]


def test_a_part_whose_whole_log_predates_the_history_is_taken_as_the_source_shows_it_now(raw, store):
    api = FakeEcfr(old_log())
    result = corpus.build(client(api), raw, store, 99, "900")
    assert result["complete"] and result["fetched"] == ["2026-06-20"]             # the title's own "up to date as of" date
    assert [u["snapshot_date"] for u in result["unavailable"]] == ["2025-11-30", "2025-12-01"]
    listed = corpus.manifest(raw, store, 99, "900")
    assert [(s["snapshot_date"], s["roles"]) for s in listed["snapshots"]] == [("2026-06-20", [corpus.CURRENT_TEXT])]
    assert listed["counts"]["sections"] > 0 and len(listed["unavailable"]) == 2
    assert listed["snapshots"][0]["snapshot_basis"] == "ecfr_point_in_time_request"   # an observation date, nothing more
    assert corpus.verify(listed, raw, store)["ok"]
    before = len(api.calls)
    again = corpus.build(client(api), raw, store, 99, "900")                       # resumes: the log only
    assert again["fetched"] == [] and again["complete"] and len(api.calls) - before == 1
    assert corpus.manifest(raw, store, 99, "900") == listed


def test_the_current_text_is_asked_for_only_when_the_plan_gave_nothing(built, raw, store):
    api, _ = built
    assert not any(url.endswith("/titles.json") for url in api.calls)
    assert all(s["roles"] != [corpus.CURRENT_TEXT] for s in corpus.manifest(raw, store, 99, "900")["snapshots"])


@pytest.mark.parametrize("titles", [{"titles": []}, {"titles": [{"number": 99}]}, {"nothing": 1},
                                    {"titles": [{"number": 99, "up_to_date_as_of": "soon"}]}])
def test_no_usable_current_date_leaves_the_build_incomplete_and_guesses_none(raw, store, titles):
    api = FakeEcfr(old_log())
    api.titles = titles
    result = corpus.build(client(api), raw, store, 99, "900")
    assert not result["complete"] and result["fetched"] == [] and "no usable date" in result["failed"][0]["error"]
    assert not any("/full/2026" in url for url in api.calls)
    assert corpus.manifest(raw, store, 99, "900")["counts"]["snapshots"] == 0


def test_a_failed_planned_snapshot_is_not_papered_over_with_the_current_text(raw, store):
    api = FakeEcfr(old_log())
    api.status[ecfr.full_url(99, "2025-12-01", "900")] = 500
    result = corpus.build(client(api), raw, store, 99, "900")
    assert not result["complete"] and not any(url.endswith("/titles.json") for url in api.calls)


def test_verify_reports_missing_artifacts_and_version_drift(built, raw, store, tmp_path):
    from regkg.storage.raw import RawStore
    from regkg.store import CanonicalStore
    listed = corpus.manifest(raw, store, 99, "900")
    with CanonicalStore(tmp_path / "empty.sqlite") as empty:
        report = corpus.verify(listed, RawStore(tmp_path / "empty_raw"), empty)
    assert not report["ok"] and any("not in the local raw store" in p for p in report["problems"])
    assert any("listed but not in the local store" in p for p in report["problems"])
    tampered = json.loads(json.dumps(listed))
    tampered["section_versions"].pop()
    tampered["section_versions"][0]["artifacts"] = ["e" * 64]
    problems = corpus.verify(tampered, raw, store)["problems"]
    assert any("in the local store but not listed" in p for p in problems)
    assert any("does not trace to any listed artifact" in p for p in problems)


# -- step 4: link proposals --------------------------------------------------
def test_proposals_list_candidates_and_select_nothing(built, store):
    docs = [staged("2026-00010", published="2026-01-20", effective="2026-03-01"),       # effective date matches
            staged("2026-00011", published="2026-02-27", effective=None),                # publication only
            staged("2026-00012", "Proposed Rule", published="2026-03-01", effective="2026-03-01"),
            staged("2026-00013", published="2026-03-01", effective="2026-03-01", parts=("901",)),
            staged("2026-00014", published="2026-01-15", effective="2026-01-15")]        # at the start of the log
    proposals = reconcile.propose_links(store, docs, title=99, part="900")
    start, first, second = proposals
    assert start["outcome_any"] == start["outcome_effective"] == "log_start" and start["candidates"] == []
    assert [c["document_number"] for c in first["candidates"]] == ["2026-00010", "2026-00011"]
    assert first["outcome_effective"] == "one_candidate" and first["outcome_any"] == "multiple_candidates"
    assert first["candidates"][0]["effective_delta_days"] == 0 and first["candidates"][1]["basis"] == ["publication_date"]
    assert second["candidates"] == [] and second["outcome_any"] == "no_candidate"
    assert all(p["review_status"] == "staged" and p["documents_considered"] == 3 for p in proposals)
    assert all(c["treat_as_effective_law"] is False for p in proposals for c in p["candidates"])
    # nothing was turned into an assertion or a dated fact
    assert store.con.execute("SELECT COUNT(*) FROM assertions").fetchone()[0] == 0
    assert store.con.execute("SELECT COUNT(*) FROM dated_facts").fetchone()[0] == 0


def test_proposals_cover_every_change_event_once(built, store):
    proposals = reconcile.propose_links(store, [], title=99, part="900")
    covered = sorted(i for p in proposals for i in p["change_event_ids"])
    assert covered == [e["id"] for e in sorted(reconcile.change_events(store, PART), key=lambda e: e["id"])]
    summary = reconcile.summarize(proposals)
    assert summary["changes"] == 2 and summary["change_events"] == 5
    assert summary["by_effective_date"] == {"no_candidate": 2, "one_candidate": 0, "multiple_candidates": 0}


def test_tolerance_window_is_inclusive_and_validated(built, store):
    docs = [staged("2026-00020", published="2026-01-01", effective="2026-03-08"),
            staged("2026-00021", published="2026-01-01", effective="2026-03-09")]
    first = reconcile.propose_links(store, docs, title=99, part="900")[1]
    assert [c["document_number"] for c in first["candidates"]] == ["2026-00020"]
    assert reconcile.propose_links(store, docs, title=99, part="900", tolerance_days=0)[1]["candidates"] == []
    with pytest.raises(reconcile.ReconcileError):
        reconcile.propose_links(store, docs, title=99, part="900", tolerance_days=-1)


def test_proposals_are_idempotent_and_keep_earlier_runs(built, store):
    docs = [staged("2026-00010", published="2026-01-20", effective="2026-03-01")]
    reconcile.propose_links(store, docs, title=99, part="900", recorded_at="2026-12-03T00:00:00Z")
    reconcile.propose_links(store, docs, title=99, part="900", recorded_at="2026-12-04T00:00:00Z")
    assert store.con.execute("SELECT COUNT(*) FROM link_proposals").fetchone()[0] == 3
    reconcile.propose_links(store, docs + [staged("2026-00030", published="2026-03-02")], title=99, part="900")
    assert store.con.execute("SELECT COUNT(*) FROM link_proposals").fetchone()[0] == 6
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store.con.execute("DELETE FROM link_proposals")


def test_no_change_events_means_no_proposals(store):
    assert reconcile.propose_links(store, [staged("2026-00010", effective="2026-03-01")], title=99, part="900") == []


# -- command line -------------------------------------------------------------
def test_build_corpus_refuses_the_network_without_live(tmp_path, capsys):
    assert main(["--workdir", str(tmp_path), "build-corpus", "--title", "99", "--part", "900"]) == 2
    assert "--live" in capsys.readouterr().err


def test_cli_verify_changes_and_propose_links(built, raw, store, tmp_path, capsys):
    workdir = raw.root.parent
    manifest_path = tmp_path / "m.json"
    assert main(["--workdir", str(workdir), "write-manifest", "--title", "99", "--part", "900",
                 "--out", str(manifest_path)]) == 0
    assert main(["--workdir", str(workdir), "verify-corpus", str(manifest_path)]) == 0
    assert main(["--workdir", str(workdir), "changes", "--title", "99", "--part", "900"]) == 0
    capsys.readouterr()
    docs_path = tmp_path / "documents.jsonl"
    docs_path.write_text(json.dumps(staged("2026-00010", published="2026-01-20", effective="2026-03-01")) + "\n")
    out = tmp_path / "links.json"
    assert main(["--workdir", str(workdir), "propose-links", "--title", "99", "--part", "900",
                 "--documents", str(docs_path), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["review_status"] == "staged" and report["summary"]["by_effective_date"]["one_candidate"] == 1


# -- pending-amendment pointers and the log/text comparison -------------------
LINK = b'<XREF ID="20260220" REFID="3" AMDINSN="2">Link to an amendment published at 0 FR 125, Feb. 20, 2026.</XREF>\n'


def with_link(name, anchor):
    data = fixture_bytes(name)
    assert data.count(anchor) == 1
    return data.replace(anchor, anchor + b"\n" + LINK)


def test_amendment_pointer_is_a_note_not_provision_text():
    from regkg.normalize import ecfr_xml
    plain = ecfr_xml.parse(fixture_bytes("title-99_2026-01-15.xml"))
    linked = ecfr_xml.parse(with_link("title-99_2026-01-15.xml", "<HEAD>§ 900.2 Definitions.</HEAD>".encode()))
    before = {s["id"]: s for s in plain["sections"]}["/us/cfr/t99/s900.2"]
    after = {s["id"]: s for s in linked["sections"]}["/us/cfr/t99/s900.2"]
    assert after["text"] == before["text"] and after["text_sha256"] == before["text_sha256"]
    assert "Link to an amendment" not in after["text"]
    (note,) = [n for n in after["notes"] if n["kind"] == "amendment_link"]
    assert note["text"].startswith("Link to an amendment published at 0 FR 125")
    assert note["ref"] == {"AMDINSN": "2", "ID": "20260220", "REFID": "3"}


def test_pointer_coming_and_going_creates_no_new_version(raw, store):
    section = "/us/cfr/t99/s900.2"
    linked = with_link("title-99_2026-01-15.xml", "<HEAD>§ 900.2 Definitions.</HEAD>".encode())
    for day, data in (("2026-01-15", fixture_bytes("title-99_2026-01-15.xml")), ("2026-02-20", linked),
                      ("2026-02-25", fixture_bytes("title-99_2026-01-15.xml"))):
        assert ecfr.normalize(data, raw=raw, store=store, snapshot_date=day, snapshot_basis="fixture_declared",
                              source_url=f"fixture://{day}")["status"] == "ingested"
    assert len(store.history(section)) == 1
    assert store.diff("2026-01-15", "2026-02-20", PART)["changed"] == []
    links = reconcile.amendment_links(store, PART, ["2026-01-15", "2026-02-20", "2026-02-25"])
    assert [(l["provision_id"], l["snapshot_date"]) for l in links] == [(section, "2026-02-20")]
    assert "amendment_link" not in store.con.execute(
        "SELECT notes FROM provision_versions WHERE provision_id=?", (section,)).fetchone()[0]


def test_source_pointer_is_recorded_as_a_basis_for_a_candidate(raw, store):
    api = FakeEcfr()
    linked = with_link("title-99_2026-01-15.xml", "<HEAD>§ 900.2 Definitions.</HEAD>".encode())
    real = api.__call__

    def serve(url, headers, timeout):
        status, hdrs, body = real(url, headers, timeout)
        return (status, hdrs, linked) if "/full/2026-02-28/" in url else (status, hdrs, body)
    corpus.build(client(serve), raw, store, 99, "900")

    def doc(number, citation, published, effective=None):
        record = staged(number, published=published, effective=effective)
        record["source"]["citation"] = citation
        return record
    docs = [doc("2026-00040", "0 FR 120", "2026-02-20", effective="2026-09-01"),   # cited by the pointer only
            doc("2026-00041", "0 FR 130", "2026-02-20"),                            # starts after the cited page
            doc("2026-00042", "1 FR 120", "2026-02-20"),                            # other volume
            doc("2026-00043", "0 FR 100", "2026-02-19")]                            # other publication date
    first = reconcile.propose_links(store, docs, title=99, part="900", tolerance_days=3)[1]
    assert [c["document_number"] for c in first["candidates"]] == ["2026-00040"]
    (candidate,) = first["candidates"]
    assert candidate["basis"] == ["source_amendment_link"] and candidate["source_amendment_links"] == [
        "Link to an amendment published at 0 FR 125, Feb. 20, 2026."]
    assert first["outcome_effective"] == "no_candidate" and first["outcome_any"] == "one_candidate"


def test_log_is_compared_with_the_observed_text_changes(built, store):
    start, first, second = reconcile.compare_log_with_text(store, PART)
    assert start["status"] == "not_comparable"
    assert first["status"] == "agrees" and (first["added"], first["removed"], first["changed"]) == (1, 1, 2)
    assert second["status"] == "agrees" and second["changed"] == 1


def test_log_and_text_disagreement_is_reported(raw, store):
    rows = [r for r in log_rows() if not (r["identifier"] == "900.6" and r["amendment_date"] == CHANGE_1)]
    rows.append({**rows[0], "identifier": "900.4", "amendment_date": CHANGE_1, "issue_date": CHANGE_1})
    corpus.build(client(FakeEcfr(rows)), raw, store, 99, "900")
    first = reconcile.compare_log_with_text(store, PART)[1]
    assert first["status"] == "differs"
    assert first["in_log_but_text_unchanged"] == ["/us/cfr/t99/s900.4"]
    assert first["text_changed_but_not_in_log"] == ["/us/cfr/t99/s900.6"]


def test_a_logged_pointer_change_is_not_reported_as_a_text_change(raw, store):
    rows = log_rows() + [{**log_rows()[0], "identifier": "900.2", "amendment_date": "2026-02-20", "issue_date": "2026-02-20"}]
    api = FakeEcfr(rows)
    linked = with_link("title-99_2026-01-15.xml", "<HEAD>§ 900.2 Definitions.</HEAD>".encode())
    real = api.__call__

    def serve(url, headers, timeout):
        status, hdrs, body = real(url, headers, timeout)
        day = url.split("/full/")[1][:10] if "/full/" in url else ""
        return (status, hdrs, linked) if "2026-02-20" <= day < CHANGE_1 else (status, hdrs, body)
    corpus.build(client(serve), raw, store, 99, "900")
    entry = {c["amendment_date"]: c for c in reconcile.compare_log_with_text(store, PART)}["2026-02-20"]
    assert entry["status"] == "agrees" and entry["changed"] == 0
    assert entry["in_log_with_only_a_pointer_change"] == ["/us/cfr/t99/s900.2"]
    assert entry["in_log_but_text_unchanged"] == []


def test_a_logged_note_change_is_kept_and_is_not_reported_as_a_text_change(raw, store):
    """The source changes a section's citation note and logs it; the text is the same."""
    cita = b"<CITA TYPE=\"N\">[0 FR 0, Jan. 1, 2000]</CITA>"
    data = fixture_bytes("title-99_2026-01-15.xml")
    assert data.count(cita) == 1
    section = "/us/cfr/t99/s" + data[:data.index(cita)].rsplit(b'TYPE="SECTION"', 1)[0].rsplit(b'N="', 1)[1].split(b'"')[0].decode()
    number = section.rsplit("s", 1)[1]
    noted = data.replace(cita, b"<CITA TYPE=\"N\">[0 FR 0, Jan. 1, 2000, as amended at 0 FR 99, Feb. 20, 2026]</CITA>")
    rows = log_rows() + [{**log_rows()[0], "identifier": number, "amendment_date": "2026-02-20", "issue_date": "2026-02-20"}]
    api = FakeEcfr(rows)
    real = api.__call__

    def serve(url, headers, timeout):
        status, hdrs, body = real(url, headers, timeout)
        day = url.split("/full/")[1][:10] if "/full/" in url else ""
        return (status, hdrs, noted) if "2026-02-20" <= day < CHANGE_1 else (status, hdrs, body)
    corpus.build(client(serve), raw, store, 99, "900")

    entry = {c["amendment_date"]: c for c in reconcile.compare_log_with_text(store, PART)}["2026-02-20"]
    assert entry["status"] == "agrees" and entry["changed"] == 0
    assert entry["in_log_with_only_a_note_change"] == [section]
    assert entry["in_log_but_text_unchanged"] == [] and entry["in_log_with_only_a_pointer_change"] == []
    # one version, two notes: the note belongs to the observation
    assert store.as_of(section, "2026-02-19")["version"]["id"] == store.as_of(section, "2026-02-20")["version"]["id"]
    assert [n["text"] for n in store.notes_at(section, "2026-02-19")] == ["[0 FR 0, Jan. 1, 2000]"]
    assert [n["text"] for n in store.notes_at(section, "2026-02-20")] == ["[0 FR 0, Jan. 1, 2000, as amended at 0 FR 99, Feb. 20, 2026]"]
    assert store.notes_at(section, "1999-01-01") == []
    assert store.as_of(section, "2026-02-21")["observed_notes"] == store.notes_at(section, "2026-02-20")
    assert store.as_of(section, "2026-02-19")["observed_notes"] != store.as_of(section, "2026-02-20")["observed_notes"]
    with pytest.raises(Exception, match="append-only"):
        store.con.execute("UPDATE observation_notes SET text='x'")
    with pytest.raises(Exception, match="append-only"):
        store.con.execute("DELETE FROM observation_notes")


def test_notes_are_added_to_a_store_recorded_before_they_were_kept(raw, store):
    corpus.build(client(FakeEcfr(log_rows())), raw, store, 99, "900")
    kept = store.con.execute("SELECT provision_id, snapshot_date, position, kind, text FROM observation_notes ORDER BY 1,2,3").fetchall()
    assert kept
    versions = store.con.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0]
    # an older store: same runs, no note rows
    store.con.execute("DROP TRIGGER observation_notes_no_delete")
    store.con.execute("DELETE FROM observation_notes")
    store.con.commit()
    replay = corpus.rebuild_from_raw(raw, store)
    assert replay["new_versions"] == 0 and replay["problems"] == []
    again = store.con.execute("SELECT provision_id, snapshot_date, position, kind, text FROM observation_notes ORDER BY 1,2,3").fetchall()
    assert [tuple(r) for r in again] == [tuple(r) for r in kept]
    corpus.rebuild_from_raw(raw, store)                              # and a second replay adds nothing
    assert store.con.execute("SELECT COUNT(*) FROM observation_notes").fetchone()[0] == len(kept)
    assert store.con.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0] == versions


# -- a parser upgrade reaches a store that already holds the text --------------------
RUN_IN = (b"<I>Applicability.</I> This part applies to",
          b"<I>Applicability</I>&#x2014;(1) <I>General.</I> Each maker must register. This part applies to")
OLD_HEADING = __import__("re").compile(r" ?\x01[^\x01\x02]{1,300}\.\x02 ?")       # what parser 1.1.0 recognised


def run_in_api():
    api = FakeEcfr(log_rows())
    real = api.__call__

    def serve(url, headers, timeout):
        status, hdrs, body = real(url, headers, timeout)
        if "/full/" in url and status == 200:
            assert body.count(RUN_IN[0]) == 1
            body = body.replace(*RUN_IN)
        return status, hdrs, body
    return serve


@pytest.fixture
def upgraded(raw, store, monkeypatch):
    """A store built by an older parser, with a candidate on it, then replayed with the current one."""
    from regkg.extract import modal
    from regkg.normalize import ecfr_xml, paragraphs
    from regkg.review import ReviewWorkflow
    with monkeypatch.context() as old:
        old.setattr(paragraphs, "_HEADING", OLD_HEADING)
        old.setattr(ecfr_xml, "PARSER_VERSION", "1.1.0")
        corpus.build(client(run_in_api()), raw, store, 99, "900")
        modal.propose_for_part(store, ReviewWorkflow(store), PART, as_of="2026-06-01")
    before = {name: store.con.execute(f"SELECT * FROM {name} ORDER BY 1,2,3").fetchall()
              for name in ("provision_versions", "observations", "snapshot_coverage", "assertions", "observation_notes")}
    replay = corpus.rebuild_from_raw(raw, store)
    return {"before": before, "replay": replay, "workflow": ReviewWorkflow(store)}


def test_a_newer_parser_adds_its_structure_and_changes_nothing_else(raw, store, upgraded):
    from regkg import impact
    from regkg.normalize.ecfr_xml import PARSER_VERSION as CURRENT
    replay, section = upgraded["replay"], "/us/cfr/t99/s900.1"
    assert replay["problems"] == [] and replay["new_versions"] == 0 and replay["new_events"] == 0
    assert replay["reparsed_snapshots"] == replay["snapshots"] > 0
    for name, rows in upgraded["before"].items():                    # every existing record is byte-for-byte the same
        assert [tuple(r) for r in store.con.execute(f"SELECT * FROM {name} ORDER BY 1,2,3")] == [tuple(r) for r in rows], name
    restructured = set(replay["versions_restructured"])
    assert restructured and all(v.startswith(section + "@") for v in restructured)

    version = store.as_of(section, "2026-06-01")["version"]
    assert version["id"] in restructured and version["structure_parser_version"] == CURRENT
    assert ["a", "1"] in [p["path"] for p in version["paragraphs"]] and ["a"] not in [p["path"] for p in version["paragraphs"]]
    history = store.structure_history(version["id"])
    assert [h["parser_version"] for h in history] == [None, CURRENT]
    assert ["a"] in [p["path"] for p in history[0]["paragraphs"]]    # the earlier reading is still there
    untouched = store.as_of("/us/cfr/t99/s900.2", "2026-06-01")["version"]
    assert untouched["structure_parser_version"] is None and len(store.structure_history(untouched["id"])) == 1

    # the candidate made on paragraph (a) is listed for re-review and is otherwise left alone
    report = impact.restructured(store, upgraded["workflow"])
    flagged = [a for a in report["assertions_to_re_review"] if a["version_id"] == version["id"]]
    assert [a["paragraph"] for a in flagged] == [section + "/a"] and flagged[0]["status"] == "candidate"
    assert flagged[0]["reason"] == "its paragraph is not in the current structure"
    assert report["counts"]["versions_restructured"] == len(restructured)
    assert upgraded["workflow"].approved() == []
    assert '"text"' not in json.dumps(report) and '"quote"' not in json.dumps(report)

    # the manifest names the parser whose reading is in force; version IDs in it are the same
    assert {s["parser_version"] for s in corpus.manifest(raw, store, 99, "900")["snapshots"]} == {CURRENT}
    again = corpus.rebuild_from_raw(raw, store)                      # a second replay adds nothing
    assert again["reparsed_snapshots"] == 0 and again["versions_restructured"] == []
    for statement in ("UPDATE version_structures SET paragraphs='[]'", "DELETE FROM version_structures"):
        with pytest.raises(Exception, match="append-only"):
            store.con.execute(statement)


def test_an_assertion_whose_paragraph_kept_its_span_is_not_flagged(store, upgraded):
    from regkg import impact
    report = impact.restructured(store, upgraded["workflow"])
    on_restructured = sum(1 for (n,) in store.con.execute(
        "SELECT COUNT(*) FROM assertions WHERE provision_version_id IN (SELECT version_id FROM version_structures)") for _ in range(n))
    assert report["counts"]["assertions_unaffected"] + report["counts"]["assertions_to_re_review"] == on_restructured
    assert report["counts"]["assertions_unaffected"] >= 1            # (b) and later paragraphs did not move


def test_a_paragraph_that_kept_its_id_but_not_its_span_is_flagged(store, upgraded, monkeypatch):
    from regkg import impact
    clean = impact.restructured(store, upgraded["workflow"])
    real = store.structure_history

    def moved(version_id):
        history = real(version_id)
        history[-1]["paragraphs"] = [dict(p, char_end=p["char_end"] + 1) for p in history[-1]["paragraphs"]]
        return history
    monkeypatch.setattr(store, "structure_history", moved)
    report = impact.restructured(store, upgraded["workflow"])
    assert report["counts"]["assertions_unaffected"] == 0
    assert report["counts"]["assertions_to_re_review"] == (
        clean["counts"]["assertions_to_re_review"] + clean["counts"]["assertions_unaffected"])
    assert "its paragraph now covers a different span of the text" in {a["reason"] for a in report["assertions_to_re_review"]}


def test_projections_use_the_structure_in_force(tmp_path, store, upgraded):
    from regkg import search
    from regkg.graph import property_graph
    index = tmp_path / "search.sqlite"
    search.build(store, index)
    con = sqlite3.connect(index)
    indexed = {r[0] for r in con.execute("SELECT paragraph_id FROM paragraphs WHERE provision_id='/us/cfr/t99/s900.1'")}
    con.close()
    assert "/us/cfr/t99/s900.1/a/1" in indexed and "/us/cfr/t99/s900.1/a" not in indexed
    # a version the newer parser could not structure is exported as unreliable, whatever the first parser thought
    version_id = sorted(upgraded["replay"]["versions_restructured"])[0]
    store.con.execute("DROP TRIGGER version_structures_no_update")
    store.con.execute("UPDATE version_structures SET hierarchy_reliable=0 WHERE version_id=?", (version_id,))
    store.con.commit()
    out = tmp_path / "graph"
    property_graph.export(store, upgraded["workflow"], out)
    row = next(line for line in (out / "nodes.csv").read_text(encoding="utf-8").splitlines() if line.startswith(version_id) or f'"{version_id}"' in line)
    assert "hierarchy_reliable" in row and "false" in row.lower()


def test_a_parser_that_reads_different_text_is_refused_in_place(raw, store, monkeypatch):
    from regkg.normalize import ecfr_xml
    from regkg.store import ReparseError
    corpus.build(client(FakeEcfr(log_rows())), raw, store, 99, "900")
    counts = [store.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("parse_runs", "provision_versions", "observations", "version_structures")]
    real = ecfr_xml.parse

    def reads_other_text(data, **kw):
        parsed = real(data, **kw)
        parsed["parser"] = {**parsed["parser"], "version": "9.9.9"}
        parsed["sections"][0]["text_sha256"] = "0" * 64
        return parsed
    monkeypatch.setattr(ecfr_xml, "parse", reads_other_text)
    replay = corpus.rebuild_from_raw(raw, store)
    assert replay["problems"] and all("reads different text" in p for p in replay["problems"])
    assert replay["reparsed_snapshots"] == 0
    assert counts == [store.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("parse_runs", "provision_versions", "observations", "version_structures")]
    parsed = reads_other_text(fixture_bytes("title-99_2026-01-15.xml"), title=99)
    with pytest.raises(ReparseError):
        store.record_snapshot(parsed, artifact_sha256=store.con.execute(
            "SELECT artifact_sha256 FROM parse_runs WHERE snapshot_date='2026-01-15'").fetchone()[0],
            source_id="x", snapshot_date="2026-01-15", snapshot_basis="fixture_declared")


# -- the committed pilot corpus records ---------------------------------------
COMMITTED = sorted((ROOT / "data" / "corpus").glob("*.manifest.json"))


@pytest.mark.parametrize("path", COMMITTED, ids=lambda p: p.name)
def test_committed_manifest_is_self_consistent_and_carries_no_text(path):
    listed = json.loads(path.read_text(encoding="utf-8"))
    artifacts = {s["artifact_sha256"] for s in listed["snapshots"]}
    assert listed["section_versions"] and all(set(v["artifacts"]) & artifacts for v in listed["section_versions"])
    assert all(s["http_status"] == 200 and s["retrieved_at"] and s["source_url"].startswith("https://www.ecfr.gov/")
               for s in listed["snapshots"])
    assert listed["counts"]["section_versions"] == len(listed["section_versions"])
    planned = {p["snapshot_date"] for p in corpus.plan(listed["change_log"]["amendment_dates"])}
    now = [s for s in listed["snapshots"] if s["roles"] == [corpus.CURRENT_TEXT]]     # only where the plan gave no text
    inside = [s for s in listed["snapshots"] if s not in now]
    assert planned == {s["snapshot_date"] for s in inside} | {u["snapshot_date"] for u in listed["unavailable"]}
    assert len(now) <= 1 and not (now and inside)
    assert set(listed) == {"manifest_version", "corpus_id", "citation", "source_id", "note", "change_log", "snapshots",
                           "unavailable", "section_versions", "counts"}
    assert not any(key in json.dumps(listed) for key in ('"text":', '"heading":', '"paragraphs":'))


@pytest.mark.parametrize("path", sorted((ROOT / "data" / "corpus").glob("*.links.json")), ids=lambda p: p.name)
def test_committed_link_proposals_are_staged_and_select_nothing(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["review_status"] == "staged" and report["proposals"]
    for proposal in report["proposals"]:
        assert proposal["review_status"] == "staged" and "selected" not in proposal
        assert proposal["outcome_any"] in reconcile.OUTCOMES
        assert all(c["treat_as_effective_law"] is False for c in proposal["candidates"])


def test_pilot_corpus_is_present():
    assert {"us-cfr-t21-pt803.manifest.json", "us-cfr-t21-pt807.manifest.json",
            "us-cfr-t21-pt820.manifest.json"} <= {p.name for p in COMMITTED}


# -- step 7: follow-up documents -------------------------------------------------
def fr(number, published, *, kind="Rule", action="Final rule.", title="Synthetic Widgets", dockets=(), rins=(),
       effective=None, pages=None, citation=None, correction_of=None, parts=("900",)):
    record = staged(number, kind=kind, published=published, effective=effective, parts=parts)
    record["source"].update(action=action, title=title, docket_ids=list(dockets), regulation_id_numbers=list(rins),
                            citation=citation, correction_of=correction_of, corrections=[])
    if pages:
        record["source"].update(start_page=pages[0], end_page=pages[1])
    return record


def test_later_documents_on_the_same_docket_or_rin_are_listed_and_nothing_is_linked():
    docs = [fr("2026-00010", "2026-01-20", dockets=["Docket No. SYN-1"], rins=["9999-AA01"]),
            fr("2026-00020", "2026-02-10", action="Final rule; correction.", dockets=["Docket  No. SYN-1"]),
            fr("2026-00030", "2026-03-05", action="Final rule; delay of effective date.", rins=["9999-AA01"], parts=("901",)),
            fr("2026-00035", "2026-03-06", kind="Proposed Rule", action="Proposed rule; withdrawal.", dockets=["Docket No. SYN-1"]),
            fr("2026-00040", "2026-03-10", dockets=["Docket No. SYN-2"]),                       # unrelated
            fr("2026-00005", "2026-01-05", dockets=["Docket No. SYN-1"]),                       # earlier, not a follow-up
            fr("2026-00050", "2026-04-01", action="Final rule; correction.",
               correction_of="https://example.test/documents/2026-00040.json")]
    rules = {r["document_number"]: r for r in reconcile.follow_ups(docs)}
    assert "2026-00035" not in rules                                    # a proposed rule is never the subject
    first = rules["2026-00010"]
    assert [d["document_number"] for d in first["later_documents"]] == ["2026-00020", "2026-00030", "2026-00035"]
    by_number = {d["document_number"]: d for d in first["later_documents"]}
    assert by_number["2026-00020"]["action_keywords"] == ["correction"] and by_number["2026-00020"]["shared_docket_ids"] == ["Docket No. SYN-1"]
    assert by_number["2026-00030"]["action_keywords"] == ["delay"] and by_number["2026-00030"]["shared_regulation_id_numbers"] == ["9999-AA01"]
    assert by_number["2026-00035"]["action_keywords"] == ["withdrawal"] and by_number["2026-00035"]["document_class"] == "proposed_rule"
    assert first["warning"] and "Unreviewed" in first["warning"] and first["review_status"] == "staged"
    assert [d["document_number"] for d in rules["2026-00005"]["later_documents"]][0] == "2026-00010"
    assert [d["document_number"] for d in rules["2026-00040"]["later_documents"]] == ["2026-00050"]
    assert rules["2026-00040"]["later_documents"][0]["named_in_correction_fields"] is True
    assert rules["2026-00050"]["later_documents"] == [] and rules["2026-00050"]["warning"] is None
    assert not any(k in r for r in rules.values() for k in ("selected", "amends", "corrects", "linked_to"))
    scoped = [r["document_number"] for r in reconcile.follow_ups(docs, title=99, part="901")]
    assert scoped == ["2026-00030"]


@pytest.mark.parametrize("action,title,expected", [
    ("Final rule; correction.", "Synthetic", ["correction"]),
    ("Final rule; correcting amendment.", "Synthetic", ["correction"]),
    ("Final rule; delay of effective date.", "Synthetic", ["delay"]),
    ("Final rule; extension of compliance date.", "Synthetic", ["delay"]),
    ("Final rule; stay.", "Synthetic", ["stay"]),
    ("Withdrawal of final rule.", "Synthetic", ["withdrawal"]),
    ("Final rule; correction and delay.", "Synthetic; Stayed", ["correction", "delay", "stay"]),
    ("Final rule; technical amendments.", "Synthetic Staying Power of Corrective Lenses", []),
    (None, None, []),
])
def test_action_keywords_read_the_publishers_wording_only(action, title, expected):
    assert reconcile.action_keywords({"source": {"action": action, "title": title}}) == expected


def test_candidates_carry_the_warning_and_page_ranges_tighten_pointer_matching(raw, store):
    api = FakeEcfr()
    linked = with_link("title-99_2026-01-15.xml", "<HEAD>§ 900.2 Definitions.</HEAD>".encode())
    real = api.__call__

    def serve(url, headers, timeout):
        status, hdrs, body = real(url, headers, timeout)
        return (status, hdrs, linked) if "/full/2026-02-28/" in url else (status, hdrs, body)
    corpus.build(client(serve), raw, store, 99, "900")
    docs = [fr("2026-00040", "2026-02-20", citation="0 FR 120", pages=(120, 130), dockets=["Docket No. SYN-1"]),
            fr("2026-00041", "2026-02-20", citation="0 FR 100", pages=(100, 110)),      # the cited page 125 is outside
            fr("2026-00042", "2026-02-20", citation="0 FR 90"),                         # no last page staged: still matches
            fr("2026-00060", "2026-05-01", action="Final rule; stay.", dockets=["Docket No. SYN-1"])]
    proposal = reconcile.propose_links(store, docs, title=99, part="900", tolerance_days=3)[1]
    found = {c["document_number"]: c for c in proposal["candidates"]}
    assert set(found) == {"2026-00040", "2026-00042"} and proposal["method"] == "date_window_v2"
    assert found["2026-00040"]["pages"] == [120, 130] and found["2026-00042"]["pages"] == [None, None]
    assert found["2026-00040"]["later_documents"] == ["2026-00060"] and "stay" in found["2026-00040"]["warning"]
    assert found["2026-00042"]["later_documents"] == [] and found["2026-00042"]["warning"] is None
    assert proposal["review_status"] == "staged" and all(c["treat_as_effective_law"] is False for c in found.values())


def test_proposed_rules_are_listed_as_proposals_and_never_as_candidates(built, store):
    docs = [fr("2026-00010", "2026-01-20", effective="2026-03-01"),
            fr("2026-00011", "2026-01-21", kind="Proposed Rule", action="Proposed rule.", effective="2026-03-01",
               dockets=["Docket No. SYN-9"]),
            fr("2026-00012", "2026-01-22", kind="Proposed Rule", action="Proposed rule.", parts=("901",))]
    (listed,) = reconcile.proposed_rules(docs, title=99, part="900")
    assert listed["document_number"] == "2026-00011" and listed["treat_as_effective_law"] is False
    assert listed["docket_ids"] == ["Docket No. SYN-9"] and listed["review_status"] == "staged"
    for proposal in reconcile.propose_links(store, docs, title=99, part="900"):
        assert "2026-00011" not in [c["document_number"] for c in proposal["candidates"]]


def test_follow_ups_command_and_digest_show_the_warning(built, raw, store, tmp_path, capsys):
    from regkg import impact
    from regkg.review import ReviewWorkflow
    docs = [fr("2026-00010", "2026-01-20", effective="2026-03-01", dockets=["Docket No. SYN-1"]),
            fr("2026-00020", "2026-02-10", action="Final rule; correction.", dockets=["Docket No. SYN-1"])]
    path = tmp_path / "documents.jsonl"
    path.write_text("".join(json.dumps(d) + "\n" for d in docs))
    workdir = raw.root.parent
    assert main(["--workdir", str(workdir), "follow-ups", "--documents", str(path), "--title", "99"]) == 2
    capsys.readouterr()
    assert main(["--workdir", str(workdir), "follow-ups", "--documents", str(path), "--title", "99", "--part", "900"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["final_rules"] == 2 and report["rules_with_later_documents"] == 1 and report["review_status"] == "staged"
    assert "not evidence that a rule stands unmodified" in report["note"]
    out = tmp_path / "links.json"
    assert main(["--workdir", str(workdir), "propose-links", "--title", "99", "--part", "900",
                 "--documents", str(path), "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["follow_ups"][0]["later_documents"] and written["proposed_rules_naming_the_part"] == []
    from regkg.store import CanonicalStore
    with CanonicalStore(workdir / "canonical.sqlite") as again:
        text = impact.digest(again, ReviewWorkflow(again), PART)
    assert "Warning: 2026-00010 has later documents on the same docket or RIN (2026-00020)" in text
