"""Appendices and images in the store and its projections, the widening migration, and bringing stores together.

Synthetic "Title 99" data only; no network.
"""
import copy
import json
import shutil
import sqlite3

import pytest

from conftest import PART, ROOT, T0
from regkg import corpus, explorer, onboard, search
from regkg.__main__ import main
from regkg.extract import modal
from regkg.ingest import ecfr
from regkg.normalize import ecfr_xml
from regkg.review import ReviewWorkflow
from regkg.storage.raw import RawStore, ArtifactCorrupt
from regkg.store import CanonicalStore, ReparseError, StoreError
from test_onboard import comparable, run
from test_parser import SYNTHETIC_13

APPENDIX = PART + "/app/appendix-a-to-subpart-b-of-part-900"
DAY = "2026-07-01"


def load(raw, store):
    return ecfr.normalize(SYNTHETIC_13, raw=raw, store=store, snapshot_date=DAY, snapshot_basis="fixture_declared",
                          source_url="fixture://ecfr/synthetic-13.xml", retrieved_at=T0, recorded_at=T0)


def test_an_appendix_is_stored_versioned_and_answered_like_a_section(raw, store):
    assert load(raw, store)["status"] == "ingested"
    kinds = dict(store.con.execute("SELECT id, kind FROM provisions"))
    assert kinds[APPENDIX] == "appendix" and sorted(kinds.values()).count("appendix") == 2
    answer = store.as_of(APPENDIX, DAY)
    assert answer["state"] == "present" and "[image not reproduced: syn99.003.gif]" in answer["version"]["text"]
    assert answer["citation"] == "99 CFR Appendix A to Subpart B of Part 900"
    assert all(p["id"] is None for p in store.get_version(answer["version"]["id"])["paragraphs"])
    assert load(raw, store)["status"] != "ingested" or store.con.execute(       # reading it again adds nothing
        "SELECT COUNT(*) FROM observations WHERE provision_id=?", (APPENDIX,)).fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        store.con.execute("UPDATE provisions SET kind='section' WHERE id=?", (APPENDIX,))


def test_projections_show_the_appendix_and_the_image_marker_and_nothing_invents_a_paragraph(raw, store, tmp_path):
    load(raw, store)
    workflow = ReviewWorkflow(store)
    listed = explorer.collect(store, workflow)["parts"][0]["sections"]
    assert [s["id"].rsplit("/", 2)[-2] == "app" for s in listed] == [False, False, True, True]   # appendices come last
    formula = next(s for s in listed if s["id"].endswith("/s900.40"))
    assert "[image not reproduced: syn99.001.gif]" in formula["versions"][0]["text"]
    search.build(store, tmp_path / "search.sqlite")
    hits = search.search(tmp_path / "search.sqlite", "synthetic layout")["hits"]
    assert hits and hits[0]["provision_id"] == APPENDIX
    candidates = modal.propose_for_part(store, workflow, PART, as_of=DAY)
    made = [a for a in workflow.queue()]
    assert candidates["counts"]["candidates"] == len(made) and made
    assert not [a for a in made if a["subject"].startswith(APPENDIX)]     # an appendix block has no paragraph to cite
    counts = corpus.manifest(raw, store, 99, "900")["counts"]
    assert counts["sections"] == 2 and counts["appendices"] == 2 and counts["section_versions"] == 4


def test_an_older_reading_without_the_appendix_cannot_be_upgraded_in_place(raw, store):
    parsed = ecfr_xml.parse(SYNTHETIC_13)
    older = copy.deepcopy(parsed)
    older["parser"]["version"] = "1.2.0"
    older["sections"] = [s for s in older["sections"] if s["kind"] == "section"]
    digest = raw.put(SYNTHETIC_13, source_id="fixture", source_url="fixture://x", retrieved_at=T0)["artifact_sha256"]
    store.record_snapshot(older, artifact_sha256=digest, source_id="fixture", snapshot_date=DAY,
                          snapshot_basis="fixture_declared", recorded_at=T0)
    before = store.con.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    with pytest.raises(ReparseError, match="Rebuild into an empty store"):
        store.record_snapshot(parsed, artifact_sha256=digest, source_id="fixture", snapshot_date=DAY,
                              snapshot_basis="fixture_declared", recorded_at=T0)
    assert store.con.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == before
    assert store.con.execute("SELECT COUNT(*) FROM provisions WHERE kind='appendix'").fetchone()[0] == 0


def _dump(path):
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY 1")]
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables if t != "schema_migrations"}
    finally:
        con.close()


def test_the_widening_migration_keeps_every_row_and_every_guard_of_an_existing_store(tmp_path, raw):
    old = tmp_path / "migrations"
    old.mkdir()
    for script in sorted((ROOT / "migrations").glob("*.sql")):
        if not script.name.startswith("0006"):               # every other table as it is today, the later ones included
            shutil.copy(script, old / script.name)
    path = tmp_path / "old.sqlite"
    sections_only = SYNTHETIC_13.replace(b'TYPE="APPENDIX"', b'TYPE="SYNTHETICOTHER"')
    with CanonicalStore(path, migrations_dir=old) as store:
        ecfr.normalize(sections_only, raw=raw, store=store, snapshot_date=DAY, snapshot_basis="fixture_declared",
                       source_url="fixture://ecfr/old.xml", retrieved_at=T0, recorded_at=T0)
        with pytest.raises(sqlite3.IntegrityError):                       # the old table refuses the new kind
            store.con.execute("INSERT INTO provisions VALUES ('x','appendix','us','cfr','c','99','900',NULL,NULL,?)", (T0,))
        store.con.rollback()
    before = _dump(path)
    assert before["provisions"] and before["observations"]
    with CanonicalStore(path) as store:
        assert _dump(path) == before
        assert store.integrity()["ok"] and not store.con.execute("PRAGMA foreign_key_check").fetchall()
        assert store.con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        for statement in ("UPDATE provisions SET citation='x'", "DELETE FROM provisions"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                store.con.execute(statement)
        with pytest.raises(sqlite3.IntegrityError):
            store.con.execute("INSERT INTO provisions VALUES ('y','chapter','us','cfr','c','99','900',NULL,NULL,?)", (T0,))
        with pytest.raises(sqlite3.IntegrityError):                       # references are enforced again
            store.con.execute("INSERT INTO observations SELECT 'missing', snapshot_date, version_id, artifact_sha256, "
                              "raw_start, raw_end, parse_run_id, recorded_at FROM observations LIMIT 1")
        store.con.rollback()
        assert load(raw, store)["status"] == "ingested"                   # and an appendix can now be recorded
        assert store.con.execute("SELECT COUNT(*) FROM provisions WHERE kind='appendix'").fetchone()[0] == 2


def test_a_table_rebuild_that_would_break_a_reference_changes_nothing(tmp_path, raw):
    path = tmp_path / "s.sqlite"
    with CanonicalStore(path) as store:
        load(raw, store)
    before = _dump(path)
    bad = tmp_path / "bad"
    shutil.copytree(ROOT / "migrations", bad)
    script = (ROOT / "migrations" / "0006_appendix_provisions.sql").read_text()
    (bad / "0099_synthetic_lossy.sql").write_text(
        script.replace("INSERT INTO provisions_wider SELECT * FROM provisions;",
                       "INSERT INTO provisions_wider SELECT * FROM provisions WHERE kind <> 'appendix';"))
    with pytest.raises(StoreError, match="broken references; nothing was changed"):
        CanonicalStore(path, migrations_dir=bad)
    assert _dump(path) == before
    with CanonicalStore(path) as store:
        assert "0099_synthetic_lossy.sql" not in {r[0] for r in store.con.execute("SELECT name FROM schema_migrations")}
        assert store.con.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_adopting_a_raw_store_copies_verified_bytes_once_and_refuses_damaged_ones(tmp_path):
    ours, theirs = RawStore(tmp_path / "a"), RawStore(tmp_path / "b")
    shared = ours.put(b"<synthetic>shared</synthetic>", source_id="fixture", source_url="fixture://1", retrieved_at=T0)
    theirs.put(b"<synthetic>shared</synthetic>", source_id="fixture", source_url="fixture://1", retrieved_at=T0)
    theirs.put(b"<synthetic>shared</synthetic>", source_id="fixture", source_url="fixture://1", retrieved_at="2026-12-04T00:00:00Z")
    new = theirs.put(b"<synthetic>new</synthetic>", source_id="fixture", source_url="fixture://2", retrieved_at=T0)
    first = ours.adopt(theirs)
    assert first == {"artifacts_copied": 1, "records_added": 2, "records_in_source": 3}
    assert ours.get(new["artifact_sha256"]) == b"<synthetic>new</synthetic>"
    assert len(ours.retrievals(shared["artifact_sha256"])) == 2          # a second retrieval is a record of its own
    assert ours.adopt(theirs) == {"artifacts_copied": 0, "records_added": 0, "records_in_source": 3}
    assert ours.verify()["ok"] and len(theirs.manifest()) == 3           # the source is left as it was

    damaged = RawStore(tmp_path / "c")
    record = damaged.put(b"<synthetic>third</synthetic>", source_id="fixture", source_url="fixture://3", retrieved_at=T0)
    path = damaged.object_path(record["artifact_sha256"])
    path.chmod(0o644)
    path.write_bytes(b"<synthetic>altered</synthetic>")
    lines = len(ours.manifest())
    with pytest.raises(ArtifactCorrupt):
        ours.adopt(damaged)
    assert not ours.has(record["artifact_sha256"]) and len(ours.manifest()) == lines


def test_a_second_working_directory_rebuilds_the_same_records_without_the_network(tmp_path, raw, store, capsys):
    first = tmp_path / "first"
    first.mkdir()
    raw, out = RawStore(first / "raw"), first / "out"
    with CanonicalStore(first / "canonical.sqlite") as original:
        report = run(first, raw, original)
        assert report["complete"]
        shutil.move(str(first / "out"), str(tmp_path / "out-first"))
    second = tmp_path / "second"
    assert main(["--workdir", str(second), "adopt-raw", str(first)]) == 0
    adopted = json.loads(capsys.readouterr().out)
    assert adopted["artifacts_copied"] > 0 and adopted["staged_runs_copied"] == 1 and adopted["raw_store"]["ok"]
    assert main(["--workdir", str(second), "adopt-raw", str(second)]) == 1       # not from itself
    assert main(["--workdir", str(second), "adopt-raw", str(tmp_path / "nowhere")]) == 1
    capsys.readouterr()
    assert main(["--workdir", str(second), "rebuild-store"]) == 0
    capsys.readouterr()
    again = tmp_path / "out-second"
    assert main(["--workdir", str(second), "rederive-part", "--title", "99", "--part", "900", "--out", str(again),
                 "--staged-until", "2026-12-03"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["complete"] and result["network"]["federal_register"]["requests_sent"] == 0
    assert result["network"]["ecfr"]["requests_sent"] is None
    for name in ("manifest", "links", "candidates", "retrieval-baseline"):
        file = f"us-cfr-t99-pt900.{name}.json"
        assert comparable(again / file) == comparable(tmp_path / "out-first" / file), name
    assert main(["--workdir", str(second), "verify-corpus", str(again / "us-cfr-t99-pt900.manifest.json")]) == 0


def test_rederiving_stops_when_the_part_or_its_staged_documents_are_not_held(tmp_path, raw, store):
    report = onboard.rederive(tmp_path, raw, store, 99, "900", out_dir=tmp_path / "out", stage_until="2026-12-03")
    assert not report["complete"] and report["stopped_at"] == "corpus" and report["files"] == {}
    load(raw, store)
    report = onboard.rederive(tmp_path, raw, store, 99, "900", out_dir=tmp_path / "out", stage_until="2026-12-03")
    assert not report["complete"] and report["stopped_at"] == "federal_register"   # it will not go and fetch them
    assert set(report["files"]) == {"manifest"}


def test_a_line_break_inside_a_paragraph_separates_words():
    data = SYNTHETIC_13.replace(b"(c) Records must be kept.", b"(c) Records<br/>must be<BR/>kept.")
    by = {s["citation"]: s for s in ecfr_xml.parse(data)["sections"]}
    assert by["99 CFR 900.40"]["text"].endswith("(c) Records must be kept.")


def test_a_diff_between_dates_reports_an_appendix_that_changed(raw, store):
    load(raw, store)
    later = SYNTHETIC_13.replace(b"Figure 1 shows the synthetic layout.", b"Figure 1 shows the revised synthetic layout.")
    ecfr.normalize(later, raw=raw, store=store, snapshot_date="2026-08-01", snapshot_basis="fixture_declared",
                   source_url="fixture://ecfr/synthetic-13b.xml", retrieved_at=T0, recorded_at=T0)
    diff = store.diff(DAY, "2026-08-01", part_id=PART)
    assert [c["provision_id"] for c in diff["changed"]] == [APPENDIX]
    assert len({entry["version_id"] for entry in store.history(APPENDIX)}) == 2


def test_rederiving_refuses_the_network_and_says_so(tmp_path, raw, store):
    load(raw, store)
    report = onboard.rederive(tmp_path, raw, store, 99, "900", out_dir=tmp_path / "out", stage_until="2026-12-03")
    assert report["stopped_at"] == "federal_register" and report["federal_register"]["staged_documents"] == 0
    assert any("offline: this run may not use the network" in p for p in report["federal_register"]["problems"])
