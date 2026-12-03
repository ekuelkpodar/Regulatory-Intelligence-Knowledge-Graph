"""NAICS reference data: the official code list as a checked, versioned reference.

The U.S. Census Bureau publishes each NAICS vintage as a workbook of codes and
titles. This module reads that workbook with the standard library, derives each
code's level and parent, and writes a plain CSV plus a manifest (source URL,
retrieval time, hashes). The raw workbook goes to the raw store like any other
artifact.

What this is for: saying whether a code *exists* in a named vintage and what the
official title is. What it is not for: deciding that a regulation applies. An
industry code is a statistical classification an establishment assigns itself;
it is at most one fact among several, and nothing here links a code to a
provision.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from .ids import sha256_hex  # noqa: F401 (re-exported for the CLI)

SOURCE_ID = "census_naics"
URLS = {"2022": "https://www.census.gov/naics/2022NAICS/2-6%20digit_2022_Codes.xlsx"}
FIELDS = ["code", "title", "level", "parent_code"]
LEVELS = {2: "sector", 3: "subsector", 4: "industry_group", 5: "naics_industry", 6: "national_industry"}
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_CODE = re.compile(r"^\d{2,6}$")
_SECTOR_RANGE = re.compile(r"^(\d{2})-(\d{2})$")
MAX_UNZIPPED = 20_000_000


class NaicsError(ValueError):
    pass


def _member(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise NaicsError(f"workbook has no {name}") from None
    if info.file_size > MAX_UNZIPPED:
        raise NaicsError(f"{name} is larger than expected")
    data = archive.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise NaicsError(f"{name} declares a document type; refusing to parse it")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise NaicsError(f"{name} is not well-formed XML: {exc}") from None


def parse_xlsx(data: bytes) -> list:
    """Return (code, title) pairs from the first worksheet, in file order.

    Expects the published layout: a header row, then sequence number, code and
    title in columns A, B and C. Rows without a code are skipped; a row with a
    code that is not a NAICS code, or with no title, is an error, so a changed
    layout fails loudly.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise NaicsError("not an xlsx workbook") from None
    with archive:
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in _member(archive, "xl/sharedStrings.xml").iter(_NS + "si"):
                strings.append("".join(t.text or "" for t in item.iter(_NS + "t")))
        sheet = _member(archive, "xl/worksheets/sheet1.xml")

    def value(cell):
        kind, v = cell.get("t"), cell.find(_NS + "v")
        if kind == "inlineStr":
            return "".join(t.text or "" for t in cell.iter(_NS + "t"))
        if v is None or v.text is None:
            return ""
        if kind == "s":
            try:
                return strings[int(v.text)]
            except (ValueError, IndexError):
                raise NaicsError(f"cell {cell.get('r')} points at a missing shared string") from None
        return v.text

    rows = []
    for row in sheet.iter(_NS + "row"):
        cells = {re.sub(r"\d", "", c.get("r", "")): " ".join(value(c).split()) for c in row.iter(_NS + "c")}
        rows.append((cells.get("B", ""), cells.get("C", "")))
    if not rows or "code" not in rows[0][0].lower() or "title" not in rows[0][1].lower():
        raise NaicsError("unexpected header row; the published layout may have changed")
    out = []
    for code, title in rows[1:]:
        if not code and not title:
            continue
        if re.fullmatch(r"\d+\.0", code):
            code = code[:-2]                                    # a numeric cell stored as a float
        if not (_CODE.match(code) or _SECTOR_RANGE.match(code)) or not title:
            raise NaicsError(f"unexpected row: code {code!r}, title {title!r}")
        out.append((code, title))
    if not out:
        raise NaicsError("no codes found")
    return out


def build_records(pairs) -> list:
    """Add level and parent to (code, title) pairs. Sector ranges such as '31-33' are kept as published."""
    codes, records = {}, []
    for code, title in pairs:
        if code in codes:
            raise NaicsError(f"code {code} appears twice")
        codes[code] = title
    sectors = {}
    for code in codes:
        match = _SECTOR_RANGE.match(code)
        for n in (range(int(match.group(1)), int(match.group(2)) + 1) if match else [int(code)] if len(code) == 2 else []):
            if f"{n:02d}" in sectors:
                raise NaicsError(f"sector {n:02d} is covered twice")
            sectors[f"{n:02d}"] = code
    for code, title in pairs:
        if _SECTOR_RANGE.match(code) or len(code) == 2:
            level, parent = 2, ""
        else:
            level = len(code)
            parent = code[:-1] if level > 3 else sectors.get(code[:2])
            if not parent or (level > 3 and parent not in codes):
                raise NaicsError(f"code {code} has no parent in the list")
        records.append({"code": code, "title": title, "level": LEVELS[level], "parent_code": parent})
    return sorted(records, key=lambda r: (r["code"][:2], len(r["code"]) if "-" not in r["code"] else 2, r["code"]))


def to_csv(records) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buffer.getvalue().encode("utf-8")


def manifest(records, *, vintage: str, artifact: dict, csv_bytes: bytes) -> dict:
    by_level = {}
    for record in records:
        by_level[record["level"]] = by_level.get(record["level"], 0) + 1
    return {
        "scheme": "naics", "vintage": vintage, "publisher": "U.S. Census Bureau",
        "source_id": SOURCE_ID, "source_url": artifact["source_url"], "retrieved_at": artifact["retrieved_at"],
        "source_artifact_sha256": artifact["artifact_sha256"], "source_byte_length": artifact["byte_length"],
        "csv_sha256": sha256_hex(csv_bytes), "codes": len(records), "by_level": dict(sorted(by_level.items())),
        "rights_note": "Published by a U.S. federal statistical agency. Treated here as freely reusable; "
                       "that reading has not been confirmed by a person.",
        "use_note": "Reference for whether a code exists in this vintage and its official title. "
                    "A code never establishes that a regulation applies.",
    }


def ingest(data: bytes, raw, *, vintage: str, source_url: str, out_dir, retrieved_at: str = None,
           http_status=None, retrieval_method: str = "http_get") -> dict:
    """Store the workbook in the raw store, then write <out_dir>/naics-<vintage>.csv and its manifest."""
    records = build_records(parse_xlsx(data))          # parse first: a bad file is quarantined, not referenced
    artifact = raw.put(data, source_id=SOURCE_ID, source_url=source_url, retrieved_at=retrieved_at,
                       http_status=http_status, source_version=vintage, source_version_basis="publisher_vintage",
                       content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       retrieval_method=retrieval_method)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    body = to_csv(records)
    (out_dir / f"naics-{vintage}.csv").write_bytes(body)
    info = manifest(records, vintage=vintage, artifact=artifact, csv_bytes=body)
    (out_dir / f"naics-{vintage}.manifest.json").write_text(json.dumps(info, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return info


class Reference:
    """One NAICS vintage loaded from the committed CSV."""

    def __init__(self, records, vintage: str):
        self.vintage = vintage
        self.records = {r["code"]: dict(r) for r in records}
        self._sector = {}
        for code in self.records:
            match = _SECTOR_RANGE.match(code)
            for n in (range(int(match.group(1)), int(match.group(2)) + 1) if match else []):
                self._sector[f"{n:02d}"] = code

    @classmethod
    def load(cls, directory, vintage: str = "2022") -> "Reference":
        """Load a vintage, refusing a CSV that does not match its manifest."""
        directory = Path(directory)
        body = (directory / f"naics-{vintage}.csv").read_bytes()
        info = json.loads((directory / f"naics-{vintage}.manifest.json").read_text(encoding="utf-8"))
        if sha256_hex(body) != info["csv_sha256"]:
            raise NaicsError("the NAICS CSV does not match the hash in its manifest")
        return cls(list(csv.DictReader(io.StringIO(body.decode("utf-8")))), info["vintage"])

    def lookup(self, code: str):
        """The record for a code, or None. A two-digit code inside a published range resolves to the range."""
        code = str(code).strip()
        return self.records.get(code) or self.records.get(self._sector.get(code, ""))

    def ancestors(self, code: str) -> list:
        out, record = [], self.lookup(code)
        while record and record["parent_code"]:
            record = self.records[record["parent_code"]]
            out.append(record["code"])
        return out


def check_hints(reference: Reference, seed_rows) -> dict:
    """Check each distinct ``naics_hint`` in the seed against a vintage.

    Reports whether the code exists and its official title next to the seed's
    own industry label. It does not judge whether the label and the code mean
    the same thing: that is an analyst's call, and the hint stays a hint.
    """
    by_hint = {}
    for row in seed_rows:
        by_hint.setdefault((row.get("naics_hint") or "").strip(), set()).add(row["industry"])
    items = []
    for hint in sorted(by_hint):
        record = reference.lookup(hint) if hint else None
        items.append({"naics_hint": hint, "seed_industries": sorted(by_hint[hint]),
                      "found": bool(record), "official_code": record["code"] if record else None,
                      "official_title": record["title"] if record else None,
                      "level": record["level"] if record else None,
                      "ancestors": reference.ancestors(hint) if record else []})
    missing = [i["naics_hint"] for i in items if not i["found"]]
    return {"scheme": "naics", "vintage": reference.vintage, "distinct_hints": len(items),
            "found": len(items) - len(missing), "not_found": missing, "items": items,
            "note": "Existence check only. Whether a seed industry label matches the official title has not been "
                    "reviewed, and a code never establishes that a regulation applies."}
