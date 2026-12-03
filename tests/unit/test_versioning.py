import sqlite3

import pytest

from conftest import ROOT, PART, ingest
from regkg.store import StoreError

S1, S3, S5, S6 = (f"/us/cfr/t99/s900.{n}" for n in (1, 3, 5, 6))


def test_changed_text_creates_a_new_version_and_keeps_the_old_one(loaded):
    history = loaded.history(S3)
    assert [h["first_observed"] for h in history] == ["2026-01-15", "2026-03-01", "2026-06-01"]
    assert history[0]["version_id"] != history[1]["version_id"]
    assert "2 years" in loaded.get_version(history[0]["version_id"])["text"]
    assert "5 years" in loaded.get_version(history[1]["version_id"])["text"]
    # the text reverts in June: the same expression is reused, not duplicated
    assert history[2]["version_id"] == history[0]["version_id"]
    assert loaded.con.execute("SELECT COUNT(*) FROM provision_versions WHERE provision_id=?", (S3,)).fetchone()[0] == 2


def test_history_never_claims_an_effective_date(loaded):
    assert all(h["effective_date"] is None for h in loaded.history(S3))


def test_date_filters(loaded):
    assert "2 years" in loaded.as_of(S3, "2026-01-15")["version"]["text"]
    assert "2 years" in loaded.as_of(S3, "2026-02-28")["version"]["text"]
    assert "5 years" in loaded.as_of(S3, "2026-03-01")["version"]["text"]
    assert "5 years" in loaded.as_of(S3, "2026-05-31")["version"]["text"]
    assert "2 years" in loaded.as_of(S3, "2026-06-01")["version"]["text"]


def test_before_the_first_snapshot_is_unknown_not_absent(loaded):
    result = loaded.as_of(S3, "2025-12-31")
    assert result["state"] == "unknown" and result["version"] is None
    assert "precedes the earliest ingested snapshot" in result["caveats"][0]
    never = loaded.as_of("/us/cfr/t99/s900.99", "2026-03-01")
    assert never["state"] == "unknown" and "never been observed" in never["caveats"][0]


def test_between_and_after_snapshots_carry_caveats(loaded):
    between = loaded.as_of(S3, "2026-02-10")
    assert between["observed_snapshot_date"] == "2026-01-15"
    assert "next snapshot is 2026-03-01" in between["caveats"][0]
    after = loaded.as_of(S3, "2026-12-01")
    assert "stale data" in after["caveats"][0]
    assert loaded.as_of(S3, "2026-03-01")["caveats"] == []


def test_removed_section_is_absent_later_and_its_text_survives(loaded):
    assert loaded.as_of(S5, "2026-01-15")["state"] == "present"
    gone = loaded.as_of(S5, "2026-03-01")
    assert gone["state"] == "absent" and gone["version"] is None
    assert [h["state"] for h in loaded.history(S5)] == ["present", "absent"]
    assert "labels printed before" in loaded.get_version(loaded.history(S5)[0]["version_id"])["text"]


def test_diff_between_dates(loaded):
    diff = loaded.diff("2026-01-15", "2026-03-01", PART)
    assert [d["provision_id"] for d in diff["added"]] == [S6]
    assert [d["provision_id"] for d in diff["removed"]] == [S5]
    changed = {d["provision_id"]: d for d in diff["changed"]}
    assert set(changed) == {S1, S3}
    assert changed[S1]["heading_changed"] and not changed[S1]["text_changed"]
    assert any(line.startswith("-(c)") and "2 years" in line for line in changed[S3]["diff"])
    assert any(line.startswith("+(c)") and "5 years" in line for line in changed[S3]["diff"])
    assert diff["unknown"] == []


def test_diff_reports_unknown_instead_of_guessing(loaded):
    diff = loaded.diff("2025-06-01", "2026-03-01", PART)
    assert diff["added"] == [] and diff["removed"] == [] and diff["changed"] == []
    assert len(diff["unknown"]) == 6


def test_ingestion_is_idempotent(raw, loaded):
    counts = lambda: [loaded.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("provisions", "provision_versions", "observations", "parse_runs")]
    before = counts()
    again = ingest(raw, loaded, "2026-03-01")
    assert again["already_recorded"] and again["new_versions"] == 0
    assert counts() == before
    assert len(raw.manifest()) == 4          # the re-retrieval itself is still logged


def test_ingestion_order_does_not_change_ids_or_answers(tmp_path, raw, loaded):
    from regkg.storage.raw import RawStore
    from regkg.store import CanonicalStore
    with CanonicalStore(tmp_path / "reverse.sqlite") as other:
        other_raw = RawStore(tmp_path / "raw2")
        for snapshot in ("2026-06-01", "2026-01-15", "2026-03-01"):
            ingest(other_raw, other, snapshot)
        versions = lambda s: sorted(r[0] for r in s.con.execute("SELECT id FROM provision_versions"))
        assert versions(other) == versions(loaded)
        for pid in (S1, S3, S5, S6):
            assert [(h["state"], h["version_id"], h["first_observed"]) for h in other.history(pid)] == \
                   [(h["state"], h["version_id"], h["first_observed"]) for h in loaded.history(pid)]
        assert other.diff("2026-01-15", "2026-03-01", PART)["removed"] == loaded.diff("2026-01-15", "2026-03-01", PART)["removed"]


def test_history_cannot_be_rewritten(loaded):
    for statement in ("UPDATE provision_versions SET text='x'", "DELETE FROM provision_versions",
                      "DELETE FROM observations", "UPDATE observations SET raw_start=0", "DELETE FROM snapshot_coverage",
                      "DELETE FROM provisions", "UPDATE parse_runs SET snapshot_date='2000-01-01'"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            loaded.con.execute(statement)


def test_every_version_traces_to_a_raw_artifact_and_citation(raw, loaded):
    rows = loaded.con.execute(
        "SELECT o.artifact_sha256, o.raw_start, o.raw_end, p.citation, v.heading FROM observations o "
        "JOIN provisions p ON p.id=o.provision_id JOIN provision_versions v ON v.id=o.version_id").fetchall()
    assert len(rows) == 15
    for row in rows:
        chunk = raw.get(row["artifact_sha256"])[row["raw_start"]:row["raw_end"]]
        number = row["citation"].split()[-1]
        assert chunk.startswith(b"<DIV8") and f"§ {number} ".encode() in chunk


def test_quarantined_input_never_reaches_the_store(raw, store):
    for name in ("malformed.xml", "block_page.html", "duplicate_conflict.xml"):
        result = ingest(raw, store, "2026-01-15", name)
        assert result["status"] == "quarantined"
        assert not raw.has(result["artifact_sha256"])
    assert store.con.execute("SELECT COUNT(*) FROM provisions").fetchone()[0] == 0
    assert all(r["error"].startswith("quarantined") for r in raw.manifest())


def test_conflicting_artifacts_for_one_date_give_unknown(raw, loaded):
    # a different artifact claiming the same snapshot date as March, with other text
    ingest(raw, loaded, "2026-03-01", "title-99_2026-01-15.xml")
    result = loaded.as_of(S3, "2026-03-01")
    assert result["state"] == "unknown" and "conflicting artifacts" in result["caveats"][0]


def test_sourced_effective_date_conflicting_with_snapshot_is_flagged(loaded):
    """Mirrors the real-world case where a published effective date precedes the date the source shows the change."""
    new_version = loaded.history(S3)[1]["version_id"]
    loaded.add_dated_fact(provision_id=S3, version_id=new_version, date_kind="legal_effective",
                          date_value="2026-02-20", source_id="synthetic_fr", source_ref="0 FR 1")
    result = loaded.as_of(S3, "2026-02-25")
    assert "2 years" in result["version"]["text"]                 # what the snapshot shows is still reported
    assert any("source conflict" in c and "2026-02-20" in c for c in result["caveats"])
    assert not any("source conflict" in c for c in loaded.as_of(S3, "2026-03-01")["caveats"])
    assert not any("source conflict" in c for c in loaded.as_of(S3, "2026-02-10")["caveats"])


def test_dates_are_validated_and_dated_facts_start_unreviewed(loaded):
    with pytest.raises(StoreError):
        loaded.as_of(S3, "March 2026")
    with pytest.raises(StoreError):
        loaded.add_dated_fact(provision_id=S3, date_kind="compliance", date_value="2026-13-40",
                              source_id="x", source_ref="y")
    fid = loaded.add_dated_fact(provision_id=S3, date_kind="compliance", date_value="2027-01-01",
                                source_id="synthetic_fr", source_ref="0 FR 1")
    assert loaded.con.execute("SELECT review_status FROM dated_facts WHERE id=?", (fid,)).fetchone()[0] == "staged"


def test_store_reopens_without_reapplying_migrations(tmp_path):
    from regkg.store import CanonicalStore
    with CanonicalStore(tmp_path / "s.sqlite") as first:
        assert first.integrity()["ok"]
    with CanonicalStore(tmp_path / "s.sqlite") as second:
        applied = [r[0] for r in second.con.execute("SELECT name FROM schema_migrations ORDER BY 1")]
        assert applied == sorted(p.name for p in (ROOT / "migrations").glob("*.sql")) and len(applied) >= 2
