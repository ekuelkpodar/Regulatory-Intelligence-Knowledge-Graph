"""Bring one CFR part through every stage with one call, and summarise what is committed.

The stages already existed as separate commands; a part added by hand needs six
of them in the right order with the right file names. ``add_part`` runs them
and stops at the first stage that is incomplete, so a half-built part never
gets link proposals or candidates written for it:

1. change log and snapshots (``corpus.build``) and the manifest;
2. Federal Register rules and proposed rules listed under the part (stager);
3. link proposals, follow-ups and proposed rules (``reconcile``);
4. pattern-matched candidates on the latest snapshot (``extract.modal``);
5. the search index and the heading-to-text baseline.

Everything it writes is unreviewed, exactly as when the stages are run one by
one. It makes network requests and so is only reachable with ``--live``.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import corpus, ids, reconcile, retrieval, search
from .extract import modal
from .ingest import ecfr
from .ingest.federal_register import FederalRegisterStager
from .ingest.http import FetchError, HttpClient
from .review import ReviewWorkflow

LINKS_NOTE = ("Unreviewed. Candidates are listed, never selected. Dates are copied from the sources; none is a "
              "reviewed legal effective date.")
BASELINE_NOTE = ("heading_to_text asks whether a section's own text is found from its heading. It is not a relevance "
                 "judgement by a person and says nothing about legal questions.")
STAGE_FROM = "2016-01-01"       # the eCFR change log starts at the end of 2016


def links_report(store, documents, *, title, part, tolerance_days=reconcile.DEFAULT_TOLERANCE_DAYS) -> dict:
    proposals = reconcile.propose_links(store, documents, title=title, part=part, tolerance_days=tolerance_days)
    part_id = proposals[0]["part_id"] if proposals else None
    return {"corpus_id": part_id, "review_status": "staged", "staged_documents": len(documents),
            "summary": reconcile.summarize(proposals), "tolerance_days": tolerance_days, "method": reconcile.METHOD,
            "note": LINKS_NOTE,
            "log_against_text": reconcile.compare_log_with_text(store, part_id) if proposals else [],
            "follow_ups": reconcile.follow_ups(documents, title=title, part=part),
            "proposed_rules_naming_the_part": reconcile.proposed_rules(documents, title=title, part=part),
            "proposals": proposals}


def baseline_report(index_path, store, part_id: str) -> dict:
    result = retrieval.evaluate(index_path, store, retrieval.heading_cases(store, part_id), part_id=part_id)
    return {"benchmark": "heading_to_text", "part_id": part_id, "index": index_scope(index_path), **result,
            "note": BASELINE_NOTE}


def index_scope(index_path) -> dict:
    """What the index held when it was measured. Term weights come from the whole index, so the
    same part scores differently once other parts are added; a number means little without this."""
    con = sqlite3.connect(f"file:{index_path}?mode=ro", uri=True)
    try:
        parts = [r[0] for r in con.execute("SELECT DISTINCT part_id FROM passages ORDER BY 1")]
        versions = con.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
        paragraphs = con.execute("SELECT COUNT(*) FROM paragraphs").fetchone()[0]
    finally:
        con.close()
    return {"parts": parts, "versions": versions, "paragraphs": paragraphs}


def file_stem(title, part) -> str:
    return f"us-cfr-t{int(title)}-pt{part}"


def _write(path: Path, value) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return str(path)


def _no_network(url, headers, timeout):
    raise OSError("offline: this run may not use the network")


def rederive(workdir, raw, store, title, part, *, out_dir, stage_until: str) -> dict:
    """Write a part's committed records again from what is already held. No network.

    For a store rebuilt from raw (a new parser, or several working directories
    brought together): the snapshots and the staged Federal Register run must
    already be there. ``stage_until`` is the end date of that run.
    """
    offline = HttpClient(_no_network, max_attempts=1, min_interval=0, sleep=lambda s: None)
    return add_part(workdir, raw, store, title, part, ecfr_client=None, fr_client=offline, out_dir=out_dir,
                    stage_until=stage_until)


def add_part(workdir, raw, store, title, part, *, ecfr_client, fr_client, out_dir, stage_until: str = None) -> dict:
    """Run every stage for one part. Returns a report; ``complete`` is False if a stage stopped the run.

    With ``ecfr_client`` None nothing is fetched from the eCFR: the part must already be held.
    """
    workdir, out_dir = Path(workdir), Path(out_dir)
    part_id, stem = ids.cfr_part_id(title, part), file_stem(title, part)
    def usage():
        return {name: {"requests_sent": getattr(client, "requests_sent", None), "bytes_received": getattr(client, "bytes_received", None),
                       "request_cap": getattr(client, "max_requests", None)}
                for name, client in (("ecfr", ecfr_client), ("federal_register", fr_client))}
    report = {"part_id": part_id, "complete": False, "stopped_at": None, "files": {}, "review_status": "staged",
              "note": "Everything written is unreviewed. Candidates are pattern matches and link proposals select nothing."}

    if ecfr_client is None:
        held = ecfr.checkpoint(store, part_id)["snapshot_dates"]
        built = {"complete": bool(held), "fetched": [], "unavailable": [], "change_log": {"rows": None},
                 "failed": [] if held else [{"error": "no snapshot of this part is held"}]}
    else:
        try:
            built = corpus.build(ecfr_client, raw, store, title, part)
        except (FetchError, ValueError) as exc:
            report.update(stopped_at="corpus", error=str(exc))
            report["network"] = usage()
            return report
    report["corpus"] = {"complete": built["complete"], "fetched": len(built["fetched"]),
                        "unavailable": [u["snapshot_date"] for u in built["unavailable"]], "failed": built["failed"],
                        "change_log_rows": built["change_log"]["rows"]}
    if not built["complete"]:
        report["stopped_at"] = "corpus"       # re-run to resume; nothing further is written for a partial corpus
        report["network"] = usage()
        return report
    report["files"]["manifest"] = _write(out_dir / f"{stem}.manifest.json", corpus.manifest(raw, store, title, part))

    until = stage_until or datetime.now(timezone.utc).date().isoformat()
    try:
        staged = FederalRegisterStager(workdir / "staged", client=fr_client).stage(
            STAGE_FROM, until, types=("RULE", "PRORULE"), cfr=(title, part), window_days=4000)
    except FetchError as exc:
        report.update(stopped_at="federal_register", error=str(exc))
        report["network"] = usage()
        return report
    report["federal_register"] = {k: staged[k] for k in ("completeness", "expected_documents", "staged_documents",
                                                         "proposed_rules_staged", "problems")}
    if staged["completeness"] != "complete":
        report["stopped_at"] = "federal_register"
        report["network"] = usage()
        return report
    documents = list(FederalRegisterStager.load_documents(Path(staged["documents_path"])).values())

    links = links_report(store, documents, title=title, part=part)
    report["files"]["links"] = _write(out_dir / f"{stem}.links.json", links)
    report["links"] = {"summary": links["summary"],
                       "log_disagrees_with_text": [e["amendment_date"] for e in links["log_against_text"]
                                                   if e["status"] not in ("agrees", "not_comparable")],
                       "rules_with_later_documents": sum(bool(f["later_documents"]) for f in links["follow_ups"])}

    latest = ecfr.checkpoint(store, part_id)["latest"]
    candidates = modal.propose_for_part(store, ReviewWorkflow(store), part_id, as_of=latest)
    report["files"]["candidates"] = _write(out_dir / f"{stem}.candidates.json", candidates)
    report["candidates"] = {"as_of": latest, **candidates["counts"]}

    index_path = workdir / "search.sqlite"
    report["search"] = search.build(store, index_path)
    baseline = baseline_report(index_path, store, part_id)
    report["files"]["retrieval_baseline"] = _write(out_dir / f"{stem}.retrieval-baseline.json", baseline)
    report["retrieval_baseline"] = {"cases": baseline["cases"], "lexical": baseline["lexical"]}
    report["complete"] = True
    report["network"] = usage()
    return report


def status(directory) -> dict:
    """What the committed records say about each part. Reads files only."""
    directory, parts = Path(directory), []
    for path in sorted(directory.glob("*.manifest.json")):
        stem = path.name[:-len(".manifest.json")]
        manifest = json.loads(path.read_text(encoding="utf-8"))

        def load(suffix):
            other = directory / f"{stem}.{suffix}.json"
            return json.loads(other.read_text(encoding="utf-8")) if other.exists() else None
        links, candidates, baseline = load("links"), load("candidates"), load("retrieval-baseline")
        parts.append({
            "corpus_id": manifest["corpus_id"], "citation": manifest["citation"], **manifest["counts"],
            "changes": links["summary"]["changes"] if links else None,
            "rules_with_later_documents": sum(bool(f["later_documents"]) for f in links.get("follow_ups", [])) if links else None,
            "candidates": candidates["counts"]["candidates"] if candidates else None,
            "baseline_recall_at_1": baseline["lexical"]["recall_at_1"] if baseline else None,
            "missing_files": [s for s, v in (("links", links), ("candidates", candidates),
                                             ("retrieval-baseline", baseline)) if v is None]})
    def total(key):
        return sum(p[key] or 0 for p in parts)
    return {"parts": parts, "review_status": "staged",
            "totals": {"parts": len(parts), "sections": total("sections"), "section_versions": total("section_versions"),
                       "snapshots": total("snapshots"), "changes": total("changes"), "candidates": total("candidates")},
            "note": "Counts from committed files. Nothing here has been reviewed."}
