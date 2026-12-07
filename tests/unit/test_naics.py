"""NAICS reference data: workbook parsing, hierarchy, manifest, and the seed check.

The workbooks are built in memory with made-up sector 99 ("Synthetic ..."), which
no NAICS vintage contains. One test reads the committed reference; none uses the network.
"""
import io
import json
import zipfile
from xml.sax.saxutils import escape

import pytest

from conftest import ROOT, T0
from regkg import naics
from regkg.__main__ import main
from regkg.storage.raw import RawStore

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
ROWS = [("Seq. No.", "2099 NAICS US Code", "2099 NAICS US Title"), ("", "", ""),
        (1, "97-98", "Synthetic Paired Sector"), (2, 971, "Synthetic Subsector A "), (3, 9711, "Synthetic Group"),
        (4, 97111, "Synthetic Industry"), (5, 971110, "Synthetic National Industry"), (6, 981, "Synthetic Subsector B"),
        (7, 99, "Synthetic Sector <&>"), (8, 991, "Synthetic Subsector C")]


def workbook(rows=ROWS, sheet=None, extra=None) -> bytes:
    strings, cells = [], []
    for r, row in enumerate(rows, start=1):
        line = ""
        for col, value in zip("ABC", row):
            if value == "":
                line += f'<c r="{col}{r}"/>'
            elif isinstance(value, int):
                line += f'<c r="{col}{r}"><v>{value}</v></c>'
            else:
                strings.append(value)
                line += f'<c r="{col}{r}" t="s"><v>{len(strings) - 1}</v></c>'
        cells.append(f'<row r="{r}">{line}</row>')
    shared = f'<sst {NS}>' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>"
    body = sheet or f'<worksheet {NS}><sheetData>{"".join(cells)}</sheetData></worksheet>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # A fixed entry time: zipfile stamps the clock otherwise, so two calls a second apart gave different bytes.
        for name, data in [("xl/sharedStrings.xml", shared), ("xl/worksheets/sheet1.xml", body), *(extra or {}).items()]:
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


def test_the_synthetic_workbook_is_the_same_bytes_whenever_it_is_built(monkeypatch):
    import time
    first = workbook()
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)
    assert workbook() == first


def test_workbook_rows_become_codes_with_level_and_parent():
    pairs = naics.parse_xlsx(workbook())
    assert pairs[0] == ("97-98", "Synthetic Paired Sector") and ("971", "Synthetic Subsector A") in pairs
    assert ("99", "Synthetic Sector <&>") in pairs and len(pairs) == 8
    records = {r["code"]: r for r in naics.build_records(pairs)}
    assert (records["97-98"]["level"], records["97-98"]["parent_code"]) == ("sector", "")
    assert records["971"]["parent_code"] == "97-98" and records["981"]["parent_code"] == "97-98"   # range is the parent
    assert records["991"]["parent_code"] == "99" and records["9711"]["parent_code"] == "971"
    assert [records[c]["level"] for c in ("971", "9711", "97111", "971110")] == [
        "subsector", "industry_group", "naics_industry", "national_industry"]
    assert naics.to_csv(naics.build_records(pairs)) == naics.to_csv(naics.build_records(list(reversed(pairs))))


@pytest.mark.parametrize("data,message", [
    (b"not a zip", "not an xlsx"),
    (workbook([("Name", "Value", "Other"), (1, 99, "Synthetic")]), "unexpected header"),
    (workbook(ROWS + [(9, "9x1", "Synthetic bad code")]), "unexpected row"),
    (workbook(ROWS + [(9, 992, "")]), "unexpected row"),
    (workbook(ROWS[:1]), "no codes"),
    (workbook(sheet="<worksheet><oops></worksheet>"), "not well-formed"),
    (workbook(sheet='<!DOCTYPE x [<!ENTITY a "b">]><worksheet/>'), "document type"),
])
def test_unexpected_workbooks_fail_loudly(data, message):
    with pytest.raises(naics.NaicsError, match=message):
        naics.parse_xlsx(data)


@pytest.mark.parametrize("pairs,message", [
    ([("99", "Synthetic"), ("99", "Synthetic again")], "twice"),
    ([("99", "Synthetic"), ("9911", "Synthetic orphan")], "no parent"),
    ([("981", "Synthetic subsector without a sector")], "no parent"),
    ([("97-98", "Synthetic"), ("98", "Synthetic overlap")], "covered twice"),
])
def test_inconsistent_code_lists_are_refused(pairs, message):
    with pytest.raises(naics.NaicsError, match=message):
        naics.build_records(pairs)


@pytest.fixture
def reference_dir(tmp_path):
    raw = RawStore(tmp_path / "raw")
    info = naics.ingest(workbook(), raw, vintage="2099", source_url="fixture://census/synthetic.xlsx",
                        out_dir=tmp_path / "ref", retrieved_at=T0, retrieval_method="local_fixture")
    return tmp_path / "ref", raw, info


def test_ingest_keeps_the_workbook_and_writes_a_traceable_reference(reference_dir):
    directory, raw, info = reference_dir
    assert raw.get(info["source_artifact_sha256"]) == workbook() and raw.verify()["ok"]
    line = raw.manifest()[-1]
    assert (line["source_id"], line["source_version"], line["retrieved_at"]) == ("census_naics", "2099", T0)
    assert info["codes"] == 8 and info["by_level"]["sector"] == 2 and info["source_url"].startswith("fixture://")
    assert "never establishes that a regulation applies" in info["use_note"] and "not been confirmed" in info["rights_note"]
    assert json.loads((directory / "naics-2099.manifest.json").read_text()) == info
    reference = naics.Reference.load(directory, "2099")
    assert reference.vintage == "2099" and reference.lookup("9711")["title"] == "Synthetic Group"
    assert reference.lookup("97")["code"] == "97-98" and reference.lookup(" 98 ")["code"] == "97-98"
    assert reference.lookup("96") is None and reference.lookup("9712") is None and reference.lookup("") is None
    assert reference.ancestors("971110") == ["97111", "9711", "971", "97-98"] and reference.ancestors("99") == []


def test_a_bad_workbook_is_never_stored_as_reference(tmp_path):
    raw = RawStore(tmp_path / "raw")
    with pytest.raises(naics.NaicsError):
        naics.ingest(b"<html>blocked</html>", raw, vintage="2099", source_url="fixture://x", out_dir=tmp_path / "ref")
    assert raw.manifest() == [] and not (tmp_path / "ref").exists()


def test_an_edited_reference_file_is_refused(reference_dir):
    directory, _, _ = reference_dir
    path = directory / "naics-2099.csv"
    path.write_bytes(path.read_bytes().replace(b"Synthetic Group", b"Synthetic Edited"))
    with pytest.raises(naics.NaicsError, match="does not match"):
        naics.Reference.load(directory, "2099")


def test_seed_hints_are_checked_for_existence_and_nothing_more(reference_dir):
    directory, _, _ = reference_dir
    seed = [{"industry": "Synthetic widgets", "naics_hint": "9711"}, {"industry": "Synthetic gadgets", "naics_hint": "9711"},
            {"industry": "Synthetic paired", "naics_hint": "98"}, {"industry": "Synthetic unknown", "naics_hint": "9799"},
            {"industry": "Synthetic blank", "naics_hint": ""}]
    report = naics.check_hints(naics.Reference.load(directory, "2099"), seed)
    items = {i["naics_hint"]: i for i in report["items"]}
    assert report["distinct_hints"] == 4 and report["found"] == 2 and report["not_found"] == ["", "9799"]
    assert items["9711"]["seed_industries"] == ["Synthetic gadgets", "Synthetic widgets"]
    assert items["9711"]["official_title"] == "Synthetic Group" and items["9711"]["ancestors"] == ["971", "97-98"]
    assert items["98"]["official_code"] == "97-98" and items["9799"]["official_title"] is None
    assert "Existence check only" in report["note"]
    assert not any(k in i for i in report["items"] for k in ("matches", "applies", "applicable", "confidence"))


def test_commands_need_live_for_the_network_and_work_offline_otherwise(reference_dir, tmp_path, capsys):
    directory, _, _ = reference_dir
    work = ["--workdir", str(tmp_path)]
    assert main(work + ["fetch-naics", "--out", str(tmp_path / "never")]) == 2 and not (tmp_path / "never").exists()
    capsys.readouterr()
    assert main(work + ["verify-naics", "--vintage", "2099", "--reference", str(directory)]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified == {"codes": 8, "csv_matches_manifest": True, "csv_matches_raw_workbook": True, "raw_workbook_held": True}
    seed = tmp_path / "seed.psv"
    seed.write_text("industry|naics_hint\nSynthetic widgets|9711\nSynthetic unknown|9799\n")
    out = tmp_path / "check.json"
    assert main(work + ["check-naics", "--vintage", "2099", "--reference", str(directory), "--seed", str(seed),
                        "--out", str(out)]) == 1                                     # an unknown hint is a failure
    assert json.loads(out.read_text())["not_found"] == ["9799"]
    assert main(work + ["check-naics", "--vintage", "2098", "--reference", str(directory)]) == 1


def test_committed_reference_is_consistent_and_covers_every_seed_hint():
    directory = ROOT / "data" / "reference"
    reference = naics.Reference.load(directory)                                      # hash-checked against the manifest
    info = json.loads((directory / "naics-2022.manifest.json").read_text())
    assert info["vintage"] == "2022" and info["codes"] == len(reference.records) and info["source_url"].startswith("https://www.census.gov/")
    assert len(info["source_artifact_sha256"]) == 64 and info["retrieved_at"].endswith("Z")
    assert sum(info["by_level"].values()) == info["codes"]
    for record in reference.records.values():
        assert record["parent_code"] == "" or record["parent_code"] in reference.records
    committed = json.loads((directory / "seed-naics-check.json").read_text())
    import csv
    with (ROOT / "data" / "seed.psv").open(encoding="utf-8", newline="") as handle:
        assert naics.check_hints(reference, list(csv.DictReader(handle, delimiter="|"))) == committed
    assert committed["not_found"] == [] and committed["distinct_hints"] == 43
