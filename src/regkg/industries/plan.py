"""A deduplicated ingestion plan for one or more industries. A dry run: it reads files and writes nothing.

Regulatory text is held once. Two industries that name the same CFR part get
one job, and the job lists both. A job's key depends only on the source, the
canonical target, the scope and the adapter version, never on which industry
asked or in what order, so the same plan can be made again and compared.

The plan knows what is already committed under ``data/corpus`` and nothing
else. It does not know how many requests, bytes or review items a part that has
never been fetched will need, and says ``null`` rather than guess. It makes no
request and has no way to: executing a plan is a separate, later step.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .. import ids, onboard

PLAN_VERSION = 1
DEFAULT_CORPUS = Path("data") / "corpus"
# what a job against each source would run, and the scope it would ask for; a change to either is a different job
ADAPTERS = {"ecfr_versioner_v1": {"adapter": "onboard.add_part", "adapter_version": "1",
                                  "scope": {"kind": "part_history", "from": onboard.STAGE_FROM}}}
STATES = ("planned", "running", "partial", "retryable_failed", "blocked", "quarantined", "succeeded", "verified")
COMMITTED_FILES = ("links", "candidates", "retrieval-baseline", "fr-text")
NOTE = ("A dry run. Nothing was fetched and nothing was written to a store. Targets are candidates named in the "
        "taxonomy; none has been verified against the source, and a planned job says nothing about whether a "
        "provision applies to anyone. 'succeeded' means the committed files exist, not that anything was reviewed.")


def job_key(source_id: str, target_id: str, scope: dict, adapter_version: str) -> str:
    payload = ids.canonical_json({"source": source_id, "target": target_id, "scope": scope,
                                  "adapter_version": adapter_version, "plan_version": PLAN_VERSION})
    return "job_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def committed(corpus_dir, title, part):
    """What the committed files say about a part, or None if it has no manifest."""
    corpus_dir, stem = Path(corpus_dir), onboard.file_stem(title, part)
    path = corpus_dir / f"{stem}.manifest.json"
    if not path.exists():
        return None
    manifest = json.loads(path.read_text(encoding="utf-8"))
    missing = [name for name in COMMITTED_FILES if not (corpus_dir / f"{stem}.{name}.json").exists()]
    candidates = None
    if "candidates" not in missing:
        candidates = json.loads((corpus_dir / f"{stem}.candidates.json").read_text(encoding="utf-8"))["counts"]["candidates"]
    return {"snapshots": manifest["counts"]["snapshots"], "snapshots_unavailable": manifest["counts"]["unavailable"],
            "sections": manifest["counts"]["sections"], "section_versions": manifest["counts"]["section_versions"],
            "candidates": candidates, "missing_files": missing}


def _order(job):
    part = job["part"]
    digits = "".join(ch for ch in part if ch.isdigit())
    return (job["source"], job["title"], int(digits or 0), part)


def _chosen(catalog, industry_ids) -> list:
    """The named profiles, each once and in rank order, so the same request always gives the same report."""
    if not industry_ids:
        return list(catalog.profiles.values())
    named = {catalog.resolve(i)["industry_id"] for i in industry_ids}
    return [p for p in catalog.profiles.values() if p["industry_id"] in named]


def build(catalog, industry_ids=None, corpus_dir=DEFAULT_CORPUS) -> dict:
    """The plan for the named industries (all of them when none is named)."""
    chosen = _chosen(catalog, industry_ids)
    jobs, unresolved, unplannable = {}, [], []
    for profile in chosen:
        for item in profile["unresolved_targets"]:
            unresolved.append({"industry_id": profile["industry_id"], **item})
        for target in catalog.targets(profile):
            adapter = ADAPTERS.get(target["source"])
            if adapter is None or catalog.sources[target["source"]]["adapter"]["status"] != "implemented":
                unplannable.append({"industry_id": profile["industry_id"], "target_id": target["target_id"],
                                    "source": target["source"], "reason": "no adapter is implemented for this source"})
                continue
            key = job_key(target["source"], target["target_id"], adapter["scope"], adapter["adapter_version"])
            job = jobs.setdefault(key, {
                "job_key": key, "source": target["source"], "target_id": target["target_id"],
                "citation": target["citation"], "title": target["title"], "part": target["part"],
                "adapter": adapter["adapter"], "adapter_version": adapter["adapter_version"], "scope": adapter["scope"],
                "requested_by": [], "target_statuses": {}})
            job["requested_by"].append(profile["industry_id"])
            job["target_statuses"][profile["industry_id"]] = target["status"]
    ordered = sorted(jobs.values(), key=_order)
    for job in ordered:
        job["requested_by"].sort()
        held = committed(corpus_dir, job["title"], job["part"])
        job["committed"] = held
        job["state"] = "planned" if held is None else ("partial" if held["missing_files"] else "succeeded")
        job["estimate"] = ({"requests": None, "storage_bytes": None, "review_items": None,
                            "basis": "unknown: the change log of this part has not been read"} if held is None else
                           {"requests": None, "storage_bytes": None, "review_items": held["candidates"],
                            "basis": "review items are the committed candidates; a refresh would need at least one "
                                     "request for the change log, and more only if it changed"})
    by_state = {state: sum(j["state"] == state for j in ordered) for state in STATES}
    references = sum(len(j["requested_by"]) for j in ordered)
    return {
        "plan_version": PLAN_VERSION, "dry_run": True, "taxonomy_version": catalog.version,
        "source_registry_version": catalog.registry_version, "industries": [p["industry_id"] for p in chosen],
        "jobs": ordered, "unresolved_targets": unresolved, "unplannable_targets": unplannable,
        "targets_by_industry": {p["industry_id"]: sorted(j["job_key"] for j in ordered if p["industry_id"] in j["requested_by"])
                                for p in chosen},
        "totals": {"industries": len(chosen), "target_references": references, "jobs": len(ordered),
                   "shared_jobs": sum(len(j["requested_by"]) > 1 for j in ordered),
                   "references_saved_by_deduplication": references - len(ordered),
                   "by_state": {k: v for k, v in by_state.items() if v},
                   "unresolved_targets": len(unresolved), "unplannable_targets": len(unplannable),
                   "estimated_requests": None, "estimated_storage_bytes": None},
        "note": NOTE}
