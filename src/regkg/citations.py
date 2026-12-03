"""Deterministic cross-reference extraction from provision text.

Finds references written in the standard CFR forms and turns them into
provision IDs:

* ``§ 803.33``, ``§ 803.3(d)``, ``§§ 803.50, 803.52, and 803.53`` - sections of
  the same title (the CFR convention for a bare section sign);
* ``part 807``, ``part 820 of this chapter`` - parts of the same title;
* ``21 CFR 820.30`` / ``21 CFR part 11`` - explicit title.

A reference is a fact about the text ("this paragraph mentions § 803.33"), not a
legal claim, so it is a projection and never an assertion. Ranges
("§§ 803.50 through 803.53") yield their two endpoints only and are flagged.
Statutes (U.S.C.), Federal Register cites and anything else are ignored.
"""
from __future__ import annotations

import re

from . import ids

_SECTION_RUN = re.compile(
    r"§§?\s*(?P<run>\d+[a-z]?\.\d+[a-z]?(?:\s?\([0-9A-Za-z]+\))*"
    r"(?:(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s+through\s+|\s+to\s+)(?:§\s*)?\d+[a-z]?\.\d+[a-z]?(?:\s?\([0-9A-Za-z]+\))*)*)")
_SECTION_TOKEN = re.compile(r"(\d+[a-z]?\.\d+[a-z]?)((?:\s?\([0-9A-Za-z]+\))*)")
_EXPLICIT = re.compile(r"\b(\d+)\s+CFR\s+(?:(parts?)\s+)?(\d+[a-z]?(?:\.\d+[a-z]?)?)((?:\([0-9A-Za-z]+\))*)")
_PART_RUN = re.compile(r"\bparts?\s+(?P<run>\d+[a-z]?(?!\.\d)\b(?:(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s+through\s+)"
                       r"\d+[a-z]?(?!\.\d)\b(?!\s+(?:work|calendar|days?|years?|months?)))*)")
_PART_TOKEN = re.compile(r"\d+[a-z]?")


def extract(text: str, title) -> list:
    """Return references found in ``text``, in order, each with its character span."""
    found, taken = [], []

    def add(start, end, target_id, kind, paragraph_path=(), basis="same_title_convention", in_range=False):
        found.append({"start": start, "end": end, "raw": text[start:end], "kind": kind, "target_id": target_id,
                      "paragraph_path": list(paragraph_path), "basis": basis, "part_of_range": in_range})

    for match in _EXPLICIT.finditer(text):
        ref_title, part_word, number, paras = match.groups()
        try:
            if "." in number and not part_word:
                add(match.start(), match.end(), ids.cfr_section_id(ref_title, number), "section",
                    re.findall(r"\(([0-9A-Za-z]+)\)", paras), basis="explicit_title")
            elif "." not in number:
                add(match.start(), match.end(), ids.cfr_part_id(ref_title, number), "part", basis="explicit_title")
            else:
                continue
        except ids.IdentifierError:
            continue
        taken.append((match.start(), match.end()))
    for match in _SECTION_RUN.finditer(text):
        run, offset = match.group("run"), match.start("run")
        ranged = bool(re.search(r"\s(?:through|to)\s", run))
        for token in _SECTION_TOKEN.finditer(run):
            try:
                target = ids.cfr_section_id(title, token.group(1))
            except ids.IdentifierError:
                continue
            add(offset + token.start(), offset + token.end(), target, "section",
                re.findall(r"\(([0-9A-Za-z]+)\)", token.group(2)), in_range=ranged)
        taken.append((match.start(), match.end()))
    for match in _PART_RUN.finditer(text):
        if any(a <= match.start() < b for a, b in taken):
            continue
        run, offset = match.group("run"), match.start("run")
        ranged = " through " in run
        for token in _PART_TOKEN.finditer(run):
            try:
                add(offset + token.start(), offset + token.end(), ids.cfr_part_id(title, token.group(0)), "part",
                    in_range=ranged)
            except ids.IdentifierError:
                continue
    return sorted(found, key=lambda r: (r["start"], r["end"]))


def for_version(store, version_id: str) -> list:
    """References in one stored version, with whether the target is in the ingested corpus."""
    version = store.get_version(version_id)
    prov = store.con.execute("SELECT title, id FROM provisions WHERE id=?", (version["provision_id"],)).fetchone()
    known = {r[0] for r in store.con.execute("SELECT id FROM provisions")}
    out = []
    for ref in extract(version["text"], prov["title"]):
        if ref["target_id"] == prov["id"]:
            continue                                    # a section mentioning itself is not a cross-reference
        ref["in_corpus"] = ref["target_id"] in known
        out.append(ref)
    return out


def edges(store, *, latest_only: bool = True) -> list:
    """Distinct (version, target provision) pairs. With ``latest_only``, only versions the latest snapshot shows."""
    latest = dict(store.con.execute("SELECT part_id, MAX(snapshot_date) FROM snapshot_coverage GROUP BY part_id").fetchall())
    rows = store.con.execute(
        "SELECT v.id, p.parent_id, MAX(o.snapshot_date) FROM provision_versions v JOIN provisions p ON p.id = v.provision_id "
        "JOIN observations o ON o.version_id = v.id GROUP BY v.id ORDER BY v.id").fetchall()
    out = []
    for version_id, part_id, last in rows:
        if latest_only and last != latest.get(part_id):
            continue
        seen = {}
        for ref in for_version(store, version_id):
            entry = seen.setdefault(ref["target_id"], {"version_id": version_id, "target_id": ref["target_id"],
                                                       "kind": ref["kind"], "in_corpus": ref["in_corpus"], "mentions": 0})
            entry["mentions"] += 1
        out += [seen[k] for k in sorted(seen)]
    return out
