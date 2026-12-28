"""Part headings and title names: kept as the source writes them, per observation, and never a version."""
import json
import sqlite3

import pytest

from conftest import UI_SOURCE
from regkg import corpus, explorer, pilot, site
from regkg.ingest import ecfr
from regkg.normalize import ecfr_xml
from regkg.review.workflow import ReviewWorkflow
from regkg.storage.raw import RawStore
from regkg.store import CanonicalStore

T0 = "2026-01-01T00:00:00Z"
PART = "/us/cfr/t99/pt902"
# Synthetic, like every fixture: a part whose heading the source changes without touching a section.
def _doc(heading: bytes) -> bytes:
    return (b'<DIV1 N="99" TYPE="TITLE"><DIV5 N="902" TYPE="PART"><HEAD>' + heading + b'</HEAD>'
            b'<DIV8 N="902.1" TYPE="SECTION"><HEAD>&#xA7; 902.1 Synthetic scope.</HEAD><P>(a) Synthetic text.</P></DIV8></DIV5></DIV1>')
OLD, NEW = _doc(b"PART 902&#x2014;SYNTHETIC OLD NAME"), _doc(b"PART 902&#x2014;SYNTHETIC NEW NAME")
# A synthetic list of titles in the shape of the source's own.
LISTING = json.dumps({"titles": [{"number": 99, "name": "Synthetic Fixtures", "up_to_date_as_of": "2026-06-01"},
                                 {"number": 98, "name": "  "}, {"number": 97, "name": None}],
                      "meta": {"date": "2026-06-01"}}).encode()


@pytest.fixture
def work(tmp_path):
    workdir = tmp_path / "work"
    pilot.run(workdir, validate=False)
    return workdir


def _put(store, raw, data, day):
    return ecfr.normalize(data, raw=raw, store=store, snapshot_date=day, snapshot_basis="fixture_declared",
                          source_url=f"fixture://ecfr/synthetic-902-{day}.xml", retrieved_at=T0, recorded_at=T0)


def test_a_part_heading_is_kept_as_written_for_each_observation_and_never_makes_a_version(work):
    raw = RawStore(work / "raw")
    with CanonicalStore(work / "canonical.sqlite") as store:
        assert store.part_heading("/us/cfr/t99/pt900") == "PART 900\u2014SYNTHETIC WIDGET QUALITY RULES"
        assert store.part_heading(PART) is None                             # nothing observed: no name, not an empty one
        _put(store, raw, OLD, "2026-02-01")
        _put(store, raw, OLD, "2026-03-01")
        versions = store.con.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0]
        _put(store, raw, NEW, "2026-04-01")
        assert store.con.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0] == versions
        assert store.part_heading(PART) == "PART 902\u2014SYNTHETIC NEW NAME"
        assert store.part_heading(PART, "2026-03-01") == "PART 902\u2014SYNTHETIC OLD NAME"
        assert store.part_heading_history(PART) == [
            {"heading": "PART 902\u2014SYNTHETIC OLD NAME", "first_observed": "2026-02-01", "last_observed": "2026-03-01"},
            {"heading": "PART 902\u2014SYNTHETIC NEW NAME", "first_observed": "2026-04-01", "last_observed": "2026-04-01"}]
        corpus.record_title_names(store, LISTING, artifact_sha256="d" * 64)
        for statement in ("UPDATE part_headings SET heading='x'", "DELETE FROM part_headings",
                          "UPDATE title_names SET name='x'", "DELETE FROM title_names"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                store.con.execute(statement)


def test_a_run_recorded_without_headings_gets_them_on_replay_and_nothing_else(tmp_path):
    parsed = ecfr_xml.parse(OLD)
    bare = dict(parsed, parts=[dict(p, heading="") for p in parsed["parts"]])     # as a store filled before headings were kept
    with CanonicalStore(tmp_path / "s.sqlite") as store:
        store.record_snapshot(bare, artifact_sha256="a" * 64, source_id="fixture", snapshot_date="2026-02-01",
                              snapshot_basis="fixture_declared", recorded_at=T0)
        assert store.part_heading(PART) is None
        counts = lambda: [store.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                          for t in ("provisions", "provision_versions", "observations", "parse_runs", "observation_notes")]
        before = counts()
        again = store.record_snapshot(parsed, artifact_sha256="a" * 64, source_id="fixture", snapshot_date="2026-02-01",
                                      snapshot_basis="fixture_declared", recorded_at=T0)
        assert again["already_recorded"] and again["headings_backfilled"] == 1 and counts() == before
        third = store.record_snapshot(parsed, artifact_sha256="a" * 64, source_id="fixture", snapshot_date="2026-02-01",
                                      snapshot_basis="fixture_declared", recorded_at=T0)
        assert third["headings_backfilled"] == 0 and store.part_heading(PART) == "PART 902\u2014SYNTHETIC OLD NAME"


def test_title_names_come_from_a_held_list_of_titles_and_the_replay_reads_it(work):
    raw = RawStore(work / "raw")
    with CanonicalStore(work / "canonical.sqlite") as store:
        assert store.title_name(99) is None and explorer.title_names(store, explorer.part_rows(store)) == {}
        held = raw.put(LISTING, source_id=ecfr.SOURCE_ID, source_url=ecfr.titles_url(), retrieved_at=T0)
        replay = corpus.rebuild_from_raw(raw, store)
        assert replay["title_names_added"] == 1 and replay["problems"] == [] and replay["new_versions"] == 0
        assert corpus.rebuild_from_raw(raw, store)["title_names_added"] == 0          # a second replay adds nothing
        assert store.title_name("99") == "Synthetic Fixtures" and store.title_name(98) is None    # a blank name is no name
        row = store.con.execute("SELECT list_date, artifact_sha256, source_id FROM title_names").fetchone()
        assert tuple(row) == ("2026-06-01", held["artifact_sha256"], ecfr.SOURCE_ID)
        later = json.dumps({"titles": [{"number": 99, "name": "Synthetic Fixtures, Renamed"}], "meta": {"date": "2026-07-01"}})
        assert corpus.record_title_names(store, later.encode(), artifact_sha256="b" * 64) == 1
        assert store.title_name(99) == "Synthetic Fixtures, Renamed"                 # the newest list is the one read
        assert store.con.execute("SELECT COUNT(*) FROM title_names").fetchone()[0] == 2


def test_the_pages_carry_the_names_the_store_holds_and_no_others(work, tmp_path):
    raw = RawStore(work / "raw")
    with CanonicalStore(work / "canonical.sqlite") as store:
        workflow = ReviewWorkflow(store)
        plain = explorer.collect(store, workflow)
        assert plain["titles"] == {} and plain["parts"][0]["heading"] == "PART 900\u2014SYNTHETIC WIDGET QUALITY RULES"
        corpus.record_title_names(store, LISTING, artifact_sha256="c" * 64)
        assert explorer.collect(store, workflow)["titles"] == {"99": "Synthetic Fixtures"}
        site.build(store, workflow, tmp_path / "out", indexable=True, base_url="https://example.invalid")
    data = lambda name: json.loads((tmp_path / "out" / name).read_text(encoding="utf-8")
                                   .split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])
    home, part = data("index.html"), data("part/us-cfr-t99-pt900.html")
    assert home["titles"] == part["titles"] == {"99": "Synthetic Fixtures"}
    assert [p["heading"] for p in home["site"]["parts"]] == ["PART 900\u2014SYNTHETIC WIDGET QUALITY RULES"]
    page = (tmp_path / "out" / "part/us-cfr-t99-pt900.html").read_text(encoding="utf-8")
    assert '<meta name="description" content="99 CFR part 900 (PART 900\u2014SYNTHETIC WIDGET QUALITY RULES) as observed' in page
    assert "not legal advice, not reviewed" in page


def test_the_template_shows_a_name_as_written_and_only_drops_the_repeated_part_number():
    page = UI_SOURCE
    assert 'const TITLES = DATA.titles || {};' in page
    assert r'const partName = h => { const m = /^PART [0-9A-Za-z]+\s*[\u2014\u2013-]+\s*(.+)$/.exec(h || ""); return m ? m[1] : (h || ""); };' in page
    assert "toLowerCase()" not in page.split("const partName", 1)[1].split("\n", 1)[0]       # the case is the source's
