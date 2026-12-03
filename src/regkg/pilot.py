"""End-to-end run over the synthetic fixtures: raw store -> parser -> versions -> candidates -> review -> RDF.

Everything here is invented test data ("Title 99"). The run exists to prove the
pipeline's behaviour, not to state anything about real law. Timestamps are fixed
so that two runs produce byte-identical exports.
"""
from __future__ import annotations

import json
from pathlib import Path

from .graph import rdf_export
from .ingest import ecfr
from .review import ReviewError, ReviewWorkflow, locate_quote
from .storage.raw import RawStore
from .store import CanonicalStore

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SNAPSHOTS = ("2026-01-15", "2026-03-01", "2026-06-01")
FIXED_TIME = "2026-12-03T00:00:00Z"


def run(workdir, fixtures: Path = FIXTURES, validate: bool = True) -> dict:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    raw = RawStore(workdir / "raw")
    store = CanonicalStore(workdir / "canonical.sqlite")
    workflow = ReviewWorkflow(store)
    report = {"ingest": [], "decisions": [], "refusals": []}

    for snapshot in SNAPSHOTS:
        path = fixtures / "ecfr" / f"title-99_{snapshot}.xml"
        result = ecfr.normalize(path.read_bytes(), raw=raw, store=store, snapshot_date=snapshot,
                                snapshot_basis="fixture_declared", source_url=f"fixture://ecfr/{path.name}",
                                retrieved_at=FIXED_TIME, recorded_at=FIXED_TIME)
        report["ingest"].append({k: result[k] for k in ("status", "snapshot_date", "sections", "new_versions",
                                                        "already_recorded", "artifact_sha256")})

    spec = json.loads((fixtures / "assertions" / "synthetic_candidates.json").read_text(encoding="utf-8"))
    for cand in spec["candidates"]:
        state = store.as_of(cand["provision"], spec["snapshot_date"])
        version = state["version"]
        span = locate_quote(version["text"], cand["quote"]) if cand["quote"] else None
        obj = cand["object"] if isinstance(cand["object"], str) else json.dumps(cand["object"], sort_keys=True)
        aid = workflow.propose(
            subject=cand["provision"], predicate=cand["predicate"], object=obj, created_by="extractor:fixture",
            method="manual_fixture", provision_version_id=version["id"] if span else None, span=span,
            quote=cand["quote"], source_legal_status=cand["source_legal_status"], recorded_at=FIXED_TIME)
        # only act on freshly created candidates, so re-running on the same workdir changes nothing
        decision = cand["decision"] if workflow.status(aid) == "candidate" else "none"
        if decision in ("approve", "attempt_approve_expect_refusal"):
            workflow.transition(aid, "reviewed", actor="reviewer:alpha", role="reviewer", at=FIXED_TIME)
            try:
                workflow.transition(aid, "approved", actor="approver:beta", role="approver", at=FIXED_TIME)
            except ReviewError as exc:
                report["refusals"].append({"key": cand["key"], "reason": str(exc)})
        elif decision == "reject":
            workflow.transition(aid, "rejected", actor="reviewer:alpha", role="reviewer", reason=cand["reason"],
                                at=FIXED_TIME)
        report["decisions"].append({"key": cand["key"], "assertion_id": aid, "status": workflow.status(aid)})

    report["diff_jan_to_mar"] = _summarize(store.diff("2026-01-15", "2026-03-01", "/us/cfr/t99/pt900"))
    report["diff_mar_to_jun"] = _summarize(store.diff("2026-03-01", "2026-06-01", "/us/cfr/t99/pt900"))
    report["history_900.3"] = store.history("/us/cfr/t99/s900.3")
    report["approved"] = [a["id"] for a in workflow.approved()]
    report["queue"] = [a["id"] for a in workflow.queue()]
    report["raw_store"] = raw.verify()
    report["store_integrity"] = store.integrity()
    report["export"] = rdf_export.export(store, workflow, workdir / "export")
    queue_path = workdir / "export" / "review_queue.json"
    queue_path.write_text(json.dumps(workflow.queue(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    report["export"]["review_queue"] = {"path": str(queue_path), "assertions": len(report["queue"])}
    if validate:
        report["shacl"] = {name: rdf_export.validate(report["export"][name]["path"])
                           for name in ("approved", "unapproved")}
    store.close()
    return report


def _summarize(diff: dict) -> dict:
    return {"added": [d["provision_id"] for d in diff["added"]],
            "removed": [d["provision_id"] for d in diff["removed"]],
            "changed": [{"provision_id": d["provision_id"], "heading_changed": d["heading_changed"],
                         "text_changed": d["text_changed"]} for d in diff["changed"]],
            "unchanged": diff["unchanged"], "unknown": diff["unknown"]}
