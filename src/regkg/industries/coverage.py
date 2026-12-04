"""Coverage per industry: what was selected, what is held, and what is missing. Reads files; a store is optional.

Coverage has a denominator, and here it is narrow on purpose: the part-level
targets a profile explicitly names. A part nobody selected is not "missing",
and a range or statute the profile only describes in words is counted
separately as unresolved, never as covered. Only the federal layer is planned;
state, tribal, territorial and local law are reported as not covered.

Numbers that are not known are ``null``, never zero. Review counts come from
the store when one is given; committed files only say how many candidates a
pattern match produced. Maturity is reported per target and stops at L3: the
levels above it need people (review, evaluation, users) and are not something
software can award.
"""
from __future__ import annotations

from . import plan as planning

LEVELS = {"L0": "identified: a stable profile and alias resolution",
          "L1": "mapped: candidate targets named, status visible",
          "L2": "ingested: the selected part is held with a manifest",
          "L3": "extracted: candidates and link proposals produced, none reviewed"}
NOTE = ("Coverage of explicitly selected federal part-level targets only. It is not the share of an industry's law "
        "that is held: unresolved targets, unselected parts and every non-federal layer are outside the denominator. "
        "A held part has not been reviewed. Nothing here says a provision applies to a company in the industry.")
STATUSES = ("candidate", "reviewed", "approved", "rejected", "disputed", "superseded", "staged", "extracted")


def _review_counts(store, part_id: str):
    """Assertions on the sections of a part, by status. None when no store was given."""
    if store is None:
        return None
    rows = store.con.execute(
        "SELECT s.status, COUNT(*) FROM assertions a JOIN assertion_status s ON s.assertion_id = a.id "
        "JOIN provisions p ON p.id = a.subject WHERE p.parent_id = ? GROUP BY s.status", (part_id,)).fetchall()
    counts = {status: 0 for status in STATUSES}
    counts.update({row[0]: row[1] for row in rows})
    return counts


def _slice(job, status, store):
    held = job["committed"]
    level = "L1" if held is None else ("L3" if held["candidates"] is not None and "links" not in held["missing_files"] else "L2")
    state = "not_attempted" if held is None else ("partial" if held["missing_files"] else "complete")
    return {"target_id": job["target_id"], "citation": job["citation"], "source": job["source"], "job_key": job["job_key"],
            "target_status": status, "state": state, "level": level, "shared_with": [],
            "sections": held["sections"] if held else None, "section_versions": held["section_versions"] if held else None,
            "snapshots": held["snapshots"] if held else None,
            "snapshots_unavailable": held["snapshots_unavailable"] if held else None,
            "pattern_candidates": held["candidates"] if held else None,
            "missing_files": held["missing_files"] if held else None,
            "assertions": _review_counts(store, job["target_id"]) if held else None}


def report(catalog, industry_ids=None, corpus_dir=planning.DEFAULT_CORPUS, store=None, as_of: str = None) -> dict:
    full = planning.build(catalog, None, corpus_dir)                       # sharing is judged across all industries
    jobs = {job["job_key"]: job for job in full["jobs"]}
    chosen = planning._chosen(catalog, industry_ids)
    industries = []
    for profile in chosen:
        iid, slices = profile["industry_id"], []
        for key in full["targets_by_industry"][iid]:
            item = _slice(jobs[key], jobs[key]["target_statuses"][iid], store)
            item["shared_with"] = [other for other in jobs[key]["requested_by"] if other != iid]
            slices.append(item)
        slices.sort(key=lambda s: planning._order(jobs[s["job_key"]]))
        expected = len(slices)
        complete = sum(s["state"] == "complete" for s in slices)
        partial = sum(s["state"] == "partial" for s in slices)
        levels = [s["level"] for s in slices]
        approved = None
        if store is not None:
            approved = sum((s["assertions"] or {}).get("approved", 0) for s in slices)
        industries.append({
            "industry_id": iid, "canonical_id": catalog.canonical_id(iid), "name": profile["name"], "rank": profile["rank"],
            "ecosystems": profile["ecosystems"], "state_primary": profile["state_primary"],
            "legacy_aliases": profile["legacy_aliases"],
            "authorities": [catalog.authorities[a]["label"] for a in profile["authorities"]],
            "regulatory_themes": profile["regulatory_themes"], "required_facts": profile["required_facts"],
            "naics_candidates": [{"code": n["code"], "vintage": n["vintage"], "status": n["status"], "fit": n["fit"]}
                                 for n in profile["naics_candidates"]],
            "targets": {"expected": expected, "attempted": complete + partial, "complete": complete, "partial": partial,
                        "not_attempted": expected - complete - partial, "blocked": None, "stale": None,
                        "verified_against_source": sum(s["target_status"] == "verified" for s in slices),
                        "coverage": {"numerator": complete, "denominator": expected,
                                     "fraction": round(complete / expected, 4) if expected else None}},
            "unresolved_targets": profile["unresolved_targets"],
            "jurisdiction": {"federal": "selected targets only",
                             **{layer: "not covered" for layer in profile["jurisdiction_layers_not_covered"]}},
            "maturity": {"lowest_slice": min(levels) if levels else "L0", "highest_slice": max(levels) if levels else "L0",
                         "slices_by_level": {level: levels.count(level) for level in ("L1", "L2", "L3") if level in levels},
                         "note": "Per selected target. Levels above L3 need people and are not assessed here."},
            "pattern_candidates": sum(s["pattern_candidates"] or 0 for s in slices) if complete + partial else None,
            "approved_assertions": approved,
            "slices": slices})
    unique = {s["job_key"]: s for i in industries for s in i["slices"]}
    return {
        "coverage_version": 1, "taxonomy_version": catalog.version, "as_of": as_of,
        "review_counts_from": "the canonical store" if store is not None else None,
        "levels": LEVELS, "industries": industries,
        "totals": {"industries": len(industries),
                   "industries_with_no_part_level_target": sum(i["targets"]["expected"] == 0 for i in industries),
                   "industries_with_a_held_target": sum(i["targets"]["attempted"] > 0 for i in industries),
                   "unique_targets": len(unique),
                   "unique_targets_complete": sum(s["state"] == "complete" for s in unique.values()),
                   "unique_targets_partial": sum(s["state"] == "partial" for s in unique.values()),
                   "target_references": sum(i["targets"]["expected"] for i in industries),
                   "unresolved_targets": sum(len(i["unresolved_targets"]) for i in industries),
                   "approved_assertions": (sum((s["assertions"] or {}).get("approved", 0) for s in unique.values())
                                           if store is not None else None)},
        "note": NOTE}
