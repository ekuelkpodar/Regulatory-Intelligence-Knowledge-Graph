"""Does each part a profile names exist in the eCFR's own table of contents? One request per CFR title.

This answers one narrow question for a person reviewing the catalog: is there
a part with this number, is it reserved, and what does the eCFR call it. A
part that exists under its heading may still be the wrong place to look for an
industry; that judgement is the reviewer's, so this never changes a target's
status. The headings are copied as published and are not regulation text.
"""
from __future__ import annotations

import json

from ..ingest import ecfr
from ..ingest.http import FetchError

NOTE = ("Existence in the eCFR's table of contents on the date given, nothing more. It does not show that a part is "
        "relevant to an industry, and no target's status was changed. 'size' is copied from the source; what it "
        "measures has not been verified.")


def titles_url() -> str:
    return f"{ecfr.BASE}/titles.json"


def structure_url(title, day: str) -> str:
    return f"{ecfr.BASE}/structure/{day}/title-{int(title)}.json"


def parts_in(structure: dict) -> dict:
    """Every part in a title's structure, by identifier, with the number of sections listed under it."""
    found = {}

    def sections(node):
        return (node.get("type") == "section") + sum(sections(child) for child in node.get("children") or [])

    def walk(node):
        if node.get("type") == "part":
            found[str(node.get("identifier"))] = {
                "heading_as_published": node.get("label_description"), "reserved": bool(node.get("reserved")),
                "size_as_reported": node.get("size"), "sections_listed": sections(node)}
            return
        for child in node.get("children") or []:
            walk(child)
    walk(structure)
    return found


def check(catalog, client, raw) -> dict:
    """Compare every part-level target with the eCFR structure. Stops asking, and says so, if a request fails."""
    wanted = {}
    for profile in catalog.profiles.values():
        for target in catalog.targets(profile):
            entry = wanted.setdefault((target["title"], target["part"]), {
                "target_id": target["target_id"], "citation": target["citation"], "requested_by": []})
            entry["requested_by"].append(profile["industry_id"])
    status, _headers, body = client.get(titles_url())
    dates = {int(t["number"]): t.get("up_to_date_as_of") for t in json.loads(body)["titles"]}
    structures, problems = {}, []
    for title in sorted({title for title, _part in wanted}):
        day = dates.get(title)
        if not day:
            problems.append({"title": title, "error": "the source gives no current date for this title"})
            continue
        url = structure_url(title, day)
        try:
            status, headers, body = client.get(url)
            parts = parts_in(json.loads(body))
        except (FetchError, ValueError) as exc:
            problems.append({"title": title, "error": str(exc)})
            continue
        record = raw.put(body, source_id=ecfr.SOURCE_ID, source_url=url, http_status=status, retrieval_method="http_get")
        structures[title] = {"as_of": day, "source_url": url, "artifact_sha256": record["artifact_sha256"],
                             "retrieved_at": record["retrieved_at"], "parts_listed": len(parts), "parts": parts}
    results = []
    for (title, part), entry in sorted(wanted.items(), key=lambda kv: (kv[0][0], int("".join(c for c in kv[0][1] if c.isdigit()) or 0))):
        held = structures.get(title)
        found = held["parts"].get(part) if held else None
        state = "not_checked" if held is None else "not_found" if found is None else "reserved" if found["reserved"] else "found"
        results.append({**entry, "requested_by": sorted(entry["requested_by"]), "result": state,
                        **(found or {"heading_as_published": None, "reserved": None, "size_as_reported": None,
                                     "sections_listed": None})})
    counts = {state: sum(r["result"] == state for r in results) for state in ("found", "reserved", "not_found", "not_checked")}
    return {"check": "ecfr_structure_existence", "taxonomy_version": catalog.version, "complete": not problems,
            "titles": {str(t): {k: v for k, v in s.items() if k != "parts"} for t, s in structures.items()},
            "problems": problems, "counts": dict(counts, targets=len(results)), "targets": results, "note": NOTE}
