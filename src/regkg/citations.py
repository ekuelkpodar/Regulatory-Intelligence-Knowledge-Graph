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

``for_version`` also lists the sections *in the ingested corpus* that lie inside
a range, marked ``range_expansion``: the range is the text's own statement, the
members are whatever the corpus holds, so sections it does not hold are missed.

``internal`` finds "paragraph (b)(1) of this section". Those are not
cross-references (they stay inside one section); ``internal_for_version`` says
whether each one resolves to a parsed paragraph, which is a check on the parser
as much as on the text.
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
_RANGE = re.compile(r"(\d+[a-z]?\.\d+[a-z]?)(?:\s?\([0-9A-Za-z]+\))*\s+(?:through|to)\s+(?:§\s*)?(\d+[a-z]?\.\d+[a-z]?)")
_DESIGNATORS = r"(?:\([0-9A-Za-z]+\))+"
_INTERNAL_RUN = re.compile(
    r"\bparagraphs?\s+(?P<run>" + _DESIGNATORS + r"(?:(?:,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s+through\s+)"
    + _DESIGNATORS + r")*)\s+of\s+this\s+section")
_SECTION_KEY = re.compile(r"/s(\d+)([a-z]?)\.(\d+)([a-z]?)$")


def extract(text: str, title) -> list:
    """Return references found in ``text``, in order, each with its character span."""
    found, taken = [], []

    def add(start, end, target_id, kind, paragraph_path=(), basis="same_title_convention", in_range=False):
        found.append({"start": start, "end": end, "raw": text[start:end], "kind": kind, "target_id": target_id,
                      "paragraph_path": list(paragraph_path), "basis": basis, "part_of_range": in_range,
                      "range_to": None})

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
        ends = {m.start(1): m.group(2) for m in _RANGE.finditer(run)}
        for token in _SECTION_TOKEN.finditer(run):
            try:
                target = ids.cfr_section_id(title, token.group(1))
            except ids.IdentifierError:
                continue
            add(offset + token.start(), offset + token.end(), target, "section",
                re.findall(r"\(([0-9A-Za-z]+)\)", token.group(2)), in_range=ranged)
            if token.start() in ends:
                try:
                    found[-1]["range_to"] = ids.cfr_section_id(title, ends[token.start()])
                except ids.IdentifierError:
                    pass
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


def section_key(provision_id: str):
    match = _SECTION_KEY.search(provision_id)
    return (int(match.group(1)), match.group(2), int(match.group(3)), match.group(4)) if match else None


def sections_between(known, start_id: str, end_id: str) -> list:
    """Sections the corpus holds strictly inside a range within one part, in order."""
    low, high = section_key(start_id), section_key(end_id)
    if not low or not high or low[:2] != high[:2] or start_id.rsplit("/s", 1)[0] != end_id.rsplit("/s", 1)[0]:
        return []
    inside = [(key, pid) for pid in known if pid.rsplit("/s", 1)[0] == start_id.rsplit("/s", 1)[0]
              and (key := section_key(pid)) and low < key < high]
    return [pid for _, pid in sorted(inside)]


def for_version(store, version_id: str) -> list:
    """References in one stored version, with whether the target is in the ingested corpus."""
    version = store.get_version(version_id)
    prov = store.con.execute("SELECT title, id FROM provisions WHERE id=?", (version["provision_id"],)).fetchone()
    known = {r[0] for r in store.con.execute("SELECT id FROM provisions")}
    out = []
    for ref in extract(version["text"], prov["title"]):
        members = sections_between(known, ref["target_id"], ref["range_to"]) if ref["range_to"] else []
        for target in [ref["target_id"]] + members:
            if target == prov["id"]:
                continue                                # a section mentioning itself is not a cross-reference
            item = dict(ref, target_id=target, in_corpus=target in known)
            if target != ref["target_id"]:
                item.update(basis="range_expansion", paragraph_path=[], range_to=None)
            out.append(item)
    return out


_LEVEL_ORDER = "anrAnr"          # (a)(1)(i)(A)(1)(i), the CFR paragraph levels in order


def _level_kinds(designator: str) -> set:
    """The paragraph levels a designator could belong to: 'a' letter, 'n' number, 'r' roman, 'A' capital."""
    if designator.isdigit():
        return {"n"}
    if designator.isupper():
        return {"A"}
    kinds = {"r"} if set(designator) <= set("ivx") else set()
    if len(designator) == 1 or len(set(designator)) == 1:      # (a), and (aa) after (z)
        kinds.add("a")
    return kinds


def _complete(path: list, previous: list) -> list:
    """Read a shortened designator against the one before it in the same run.

    The CFR writes "paragraphs (c)(1) through (4)" and "(c)(1)(i) and (iv)":
    the second designator leaves out the levels it shares with the first. It
    replaces the deepest level of the first that is of its own kind. A path
    that starts at the top level, or matches no level, is returned as written.
    """
    kinds = _level_kinds(path[0])
    for index in range(min(len(previous), len(_LEVEL_ORDER)) - 1, 0, -1):
        if _LEVEL_ORDER[index] in kinds:                 # the level's kind comes from its depth: (i) at depth 3 is roman
            return previous[:index] + path
    return path


def internal(text: str) -> list:
    """References of the form "paragraph (b)(1) of this section", each with its span and path.

    ``paragraph_path`` is the path as read; ``written_path`` is what the text
    prints, and differs when a shortened designator was completed from the one
    before it (``completed`` is then true).
    """
    found = []
    for match in _INTERNAL_RUN.finditer(text):
        run, offset = match.group("run"), match.start("run")
        ranged = " through " in run
        previous = []
        for token in re.finditer(_DESIGNATORS, run):
            written = re.findall(r"\(([0-9A-Za-z]+)\)", token.group(0))
            path = _complete(written, previous) if previous else written
            found.append({"start": offset + token.start(), "end": offset + token.end(), "raw": token.group(0),
                          "paragraph_path": path, "written_path": written, "completed": path != written,
                          "part_of_range": ranged})
            previous = path
    return found


def internal_for_version(store, version_id: str) -> list:
    """Internal paragraph references of one version and whether each resolves to a parsed paragraph.

    ``resolves`` is None when the parsed hierarchy is marked unreliable: then a
    miss says nothing. A False is a prompt to look at the text and at the parser;
    it is not a finding about the regulation. ``resolves_as`` says how it
    resolved: 'paragraph' when a parsed paragraph has that path, 'container' when
    only its sub-paragraphs do. The CFR often prints "(b)(1) ..." with no text of
    its own for (b); a reference to paragraph (b) then means everything under it.
    """
    version = store.get_version(version_id)
    paths = {tuple(p["path"]) for p in version["paragraphs"] if p.get("path")}
    containers = {path[:n] for path in paths for n in range(1, len(path))} - paths
    out = []
    for ref in internal(version["text"]):
        path, written = tuple(ref["paragraph_path"]), tuple(ref["written_path"])
        if ref["completed"] and path not in paths | containers and written in paths | containers:
            # "(c)(1)(i) and (v)" can also mean the top-level paragraph (v); the parse decides.
            ref.update(paragraph_path=list(written), completed=False)
            path = written
        ref["resolves_as"] = "paragraph" if path in paths else "container" if path in containers else None
        ref["resolves"] = (ref["resolves_as"] is not None) if version["hierarchy_reliable"] else None
        ref["paragraph_id"] = version["provision_id"] + "/" + "/".join(ref["paragraph_path"])
        out.append(ref)
    return out


def internal_summary(store) -> dict:
    """Counts of internal references over the text the latest snapshots show, with the ones that do not resolve."""
    latest = dict(store.con.execute("SELECT part_id, MAX(snapshot_date) FROM snapshot_coverage GROUP BY part_id").fetchall())
    rows = store.con.execute(
        "SELECT v.id, p.parent_id, MAX(o.snapshot_date) FROM provision_versions v JOIN provisions p ON p.id = v.provision_id "
        "JOIN observations o ON o.version_id = v.id GROUP BY v.id ORDER BY v.id").fetchall()
    out = {"references": 0, "resolved": 0, "resolved_as_container": 0, "unknown": 0, "unresolved": []}
    for version_id, part_id, last in rows:
        if last != latest.get(part_id):
            continue
        for ref in internal_for_version(store, version_id):
            out["references"] += 1
            if ref["resolves"] is None:
                out["unknown"] += 1
            elif ref["resolves"]:
                out["resolved"] += 1
                out["resolved_as_container"] += ref["resolves_as"] == "container"
            else:
                out["unresolved"].append({"version_id": version_id, "paragraph_id": ref["paragraph_id"],
                                          "start": ref["start"], "end": ref["end"]})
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
