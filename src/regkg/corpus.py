"""Pilot corpus for one CFR part: fetch plan, build, manifest and verification.

The corpus is the set of point-in-time snapshots needed to see every change the
source's own change log reports: the part on each amendment date and on the day
before it (docs/RECONCILIATION_DESIGN.md, steps 2 and 3).

The *manifest* is what gets committed: URLs, dates, hashes and version IDs. The
legal text itself stays in the local raw store and is not committed. Every date
in a manifest is an observation or a source-assigned date, never a legal
effective date.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import ids, reconcile
from .ingest import ecfr
from .ingest.http import FetchError, RequestBudgetExceeded
from .normalize import ecfr_xml

MANIFEST_VERSION = 1
CURRENT_TEXT = "current_text_when_the_plan_gave_none"


def plan(amendment_dates) -> list:
    """Snapshot dates to fetch: each amendment date and the day before it."""
    roles = {}
    for day in sorted(set(amendment_dates)):
        roles.setdefault(day, set()).add("amendment_date")
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        roles.setdefault(before, set()).add("day_before")
    return [{"snapshot_date": day, "roles": sorted(r)} for day, r in sorted(roles.items())]


def build(client, raw, store, title, part, *, retry_unavailable: bool = False) -> dict:
    """Fetch the change log and every planned snapshot not already ingested. Safe to re-run.

    A snapshot the source does not serve (HTTP 404) is recorded as unavailable and
    is not an error: the source's log can start before its retrievable history.
    A date already recorded as 404 is not requested again unless ``retry_unavailable``
    is set. Any other failure leaves the build incomplete, and says so.
    """
    part_id = ids.cfr_part_id(title, part)
    rows, record = ecfr.fetch_change_log(client, raw, title, part)
    events = reconcile.record_change_events(store, rows, title=title, part=part,
                                            artifact_sha256=record["artifact_sha256"], source_id=ecfr.SOURCE_ID)
    have = set(ecfr.checkpoint(store, part_id)["snapshot_dates"])
    known_404 = {r["source_url"]: r["retrieved_at"] for r in raw.manifest() if r.get("http_status") == 404}
    fetched, skipped, unavailable, failed = [], [], [], []
    for item in plan(reconcile.amendment_dates(store, part_id)):
        day = item["snapshot_date"]
        if day in have:
            skipped.append(day)
            continue
        url = ecfr.full_url(title, day, part)
        if url in known_404 and not retry_unavailable:
            unavailable.append({"snapshot_date": day, "error": f"HTTP 404 recorded at {known_404[url]}; not requested again"})
            continue
        try:
            got = ecfr.fetch(client, title, part, day)
        except RequestBudgetExceeded as exc:      # our own cap, not the source: stop here and record no failure against it
            failed.append({"snapshot_date": day, "error": str(exc), "budget": True})
            break
        except FetchError as exc:
            raw.record_failure(source_id=ecfr.SOURCE_ID, source_url=ecfr.full_url(title, day, part),
                               error=str(exc), http_status=exc.status)
            (unavailable if exc.status == 404 else failed).append({"snapshot_date": day, "error": str(exc)})
            continue
        result = ecfr.normalize(got.pop("data"), raw=raw, store=store, **got)
        if result["status"] == "ingested":
            fetched.append(day)
        else:
            failed.append({"snapshot_date": day, "error": f"quarantined: {result['reason']}"})
    if not failed and not have and not fetched:
        # The whole log lies before the source's retrievable history (every planned date is unavailable), so the
        # plan gives no text at all. Take the part as the source shows it now: one snapshot at the title's own
        # "up to date as of" date. It is an observation like any other and says nothing about when the text took effect.
        try:
            day = ecfr.fetch_up_to_date(client, raw, title)
            got = ecfr.fetch(client, title, part, day)
            result = ecfr.normalize(got.pop("data"), raw=raw, store=store, **got)
            if result["status"] == "ingested":
                fetched.append(day)
            else:
                failed.append({"snapshot_date": day, "error": f"quarantined: {result['reason']}"})
        except RequestBudgetExceeded as exc:
            failed.append({"snapshot_date": None, "error": str(exc), "budget": True})
        except (FetchError, ValueError) as exc:
            failed.append({"snapshot_date": None, "role": CURRENT_TEXT, "error": str(exc)})
    return {"part_id": part_id, "change_log": events, "fetched": fetched, "already_ingested": skipped,
            "unavailable": unavailable, "failed": failed, "complete": not failed}


def manifest(raw, store, title, part) -> dict:
    """Describe the corpus as it stands in the local stores. Deterministic for a given state."""
    part_id = ids.cfr_part_id(title, part)
    records = raw.manifest()
    log_url = ecfr.versions_url(title, part)
    logs = [r for r in records if r.get("source_url") == log_url and r.get("artifact_sha256")]
    events = reconcile.change_events(store, part_id)
    dates = reconcile.amendment_dates(store, part_id)
    snapshots, unavailable = [], []
    planned = plan(dates)
    # a snapshot outside the plan: the part as the source showed it when the plan itself gave no text (see build)
    outside = sorted({r[0] for r in store.con.execute(
        "SELECT DISTINCT c.snapshot_date FROM snapshot_coverage c JOIN parse_runs r ON r.id = c.parse_run_id "
        "WHERE c.part_id=? AND r.source_id=?", (part_id, ecfr.SOURCE_ID))} - {item["snapshot_date"] for item in planned})
    for item in planned + [{"snapshot_date": day, "roles": [CURRENT_TEXT]} for day in outside]:
        day, url = item["snapshot_date"], ecfr.full_url(title, item["snapshot_date"], part)
        covered = store.con.execute(
            "SELECT c.artifact_sha256, r.parser, r.parser_version, r.snapshot_basis, r.warnings, r.id "
            "FROM snapshot_coverage c JOIN parse_runs r ON r.id = c.parse_run_id "
            "WHERE c.part_id=? AND c.snapshot_date=? AND r.source_id=? ORDER BY c.artifact_sha256",
            (part_id, day, ecfr.SOURCE_ID)).fetchall()
        for row in covered:
            # an artifact parsed again by a newer parser: report the parser whose reading is in force
            latest_run = store.con.execute(
                "SELECT parser, parser_version, warnings FROM parse_runs WHERE artifact_sha256=? AND snapshot_date=? "
                "ORDER BY id DESC LIMIT 1", (row["artifact_sha256"], day)).fetchone()
            got = [r for r in records if r.get("artifact_sha256") == row["artifact_sha256"] and r.get("source_url") == url]
            first = min(got, key=lambda r: r["retrieved_at"]) if got else {}
            snapshots.append({
                "snapshot_date": day, "roles": item["roles"], "source_url": url,
                "artifact_sha256": row["artifact_sha256"], "byte_length": first.get("byte_length"),
                "retrieved_at": first.get("retrieved_at"), "http_status": first.get("http_status"),
                "snapshot_basis": row["snapshot_basis"], "parser": latest_run["parser"],
                "parser_version": latest_run["parser_version"],
                "sections": store.con.execute("SELECT COUNT(*) FROM observations WHERE parse_run_id=?",
                                              (row["id"],)).fetchone()[0],
                "parser_warnings": len(json.loads(latest_run["warnings"]))})
        if not covered:
            tried = [r for r in records if r.get("source_url") == url]
            last = tried[-1] if tried else {}
            unavailable.append({"snapshot_date": day, "roles": item["roles"], "source_url": url,
                                "attempts": len(tried),
                                "http_statuses": sorted({r["http_status"] for r in tried if r.get("http_status")}),
                                "last_error": last.get("error") or "not attempted",
                                "last_attempt_at": last.get("retrieved_at")})
    in_manifest = {s["artifact_sha256"] for s in snapshots}
    versions = []
    for row in store.con.execute(
            "SELECT o.provision_id, o.version_id, v.text_sha256, MIN(o.snapshot_date) AS first_observed, "
            "MAX(o.snapshot_date) AS last_observed FROM observations o "
            "JOIN provisions p ON p.id = o.provision_id JOIN provision_versions v ON v.id = o.version_id "
            "WHERE p.parent_id=? GROUP BY o.provision_id, o.version_id ORDER BY o.provision_id, first_observed, o.version_id",
            (part_id,)):
        artifacts = sorted({r[0] for r in store.con.execute(
            "SELECT artifact_sha256 FROM observations WHERE version_id=?", (row["version_id"],))} & in_manifest)
        versions.append({**dict(row), "artifacts": artifacts})
    return {
        "manifest_version": MANIFEST_VERSION, "corpus_id": part_id, "citation": f"{int(title)} CFR part {part}",
        "source_id": ecfr.SOURCE_ID,
        "note": ("Hashes, URLs and dates only; the text is not committed. The eCFR is an editorial compilation, "
                 "not an official edition. Snapshot dates are observation dates and amendment dates are the "
                 "source's own; neither is a legal effective date. Nothing here has been reviewed."),
        "change_log": {
            "source_url": log_url,
            "artifact_sha256": logs[-1]["artifact_sha256"] if logs else None,
            "retrieved_at": logs[-1]["retrieved_at"] if logs else None,
            "rows": len(events), "amendment_dates": dates,
            "events": [{k: e[k] for k in ("identifier", "unit_type", "amendment_date", "issue_date", "substantive",
                                           "removed")} for e in events]},
        "snapshots": snapshots, "unavailable": unavailable, "section_versions": versions,
        "counts": {"snapshots": len(snapshots), "unavailable": len(unavailable),
                   "sections": len({v["provision_id"] for v in versions if "/app/" not in v["provision_id"]}),
                   "appendices": len({v["provision_id"] for v in versions if "/app/" in v["provision_id"]}),
                   "section_versions": len(versions)},
    }


def verify(committed: dict, raw, store) -> dict:
    """Check the local stores against a committed manifest.

    Passes when every listed artifact is present and re-hashes correctly, the
    local store holds exactly the listed section versions, and every listed
    section version traces to at least one listed artifact.
    """
    title = committed["citation"].split()[0]
    part = committed["corpus_id"].rsplit("/pt", 1)[1]
    current = manifest(raw, store, title, part)
    problems = []
    listed = {s["artifact_sha256"] for s in committed["snapshots"]}
    for sha in sorted(listed | ({committed["change_log"]["artifact_sha256"]} - {None})):
        try:
            raw.get(sha)
        except KeyError:
            problems.append(f"artifact {sha} is not in the local raw store")
        except Exception as exc:  # ArtifactCorrupt
            problems.append(str(exc))
    for version in committed["section_versions"]:
        if not set(version["artifacts"]) & listed:
            problems.append(f"{version['version_id']} does not trace to any listed artifact")
    want = {(v["provision_id"], v["version_id"]) for v in committed["section_versions"]}
    got = {(v["provision_id"], v["version_id"]) for v in current["section_versions"]}
    problems += [f"listed but not in the local store: {v}" for _p, v in sorted(want - got)]
    problems += [f"in the local store but not listed: {v}" for _p, v in sorted(got - want)]
    refetched = {s["snapshot_date"] for s in current["snapshots"]} & {s["snapshot_date"] for s in committed["snapshots"]}
    differing = sorted(day for day in refetched
                       if {s["artifact_sha256"] for s in current["snapshots"] if s["snapshot_date"] == day}
                       != {s["artifact_sha256"] for s in committed["snapshots"] if s["snapshot_date"] == day})
    problems += [f"snapshot {day}: local artifact differs from the listed one" for day in differing]
    return {"corpus_id": committed["corpus_id"], "ok": not problems, "problems": problems,
            "artifacts_checked": len(listed), "section_versions_checked": len(want)}


_FULL_URL = re.compile(r"/full/(\d{4}-\d{2}-\d{2})/title-(\d+)\.xml\?part=([0-9A-Za-z]+)$")
_LOG_URL = re.compile(r"/versions/title-(\d+)\.json\?part=([0-9A-Za-z]+)$")


def record_title_names(store, data: bytes, *, artifact_sha256: str, recorded_at: str = None) -> int:
    """Record the title names in one copy of the source's list of titles. The names are kept as written."""
    listing = json.loads(data.decode("utf-8"))
    day = (listing.get("meta") or {}).get("date")
    return store.record_title_names(listing["titles"], artifact_sha256=artifact_sha256, source_id=ecfr.SOURCE_ID,
                                    list_date=day if isinstance(day, str) else None, recorded_at=recorded_at)


def rebuild_from_raw(raw, store) -> dict:
    """Replay every eCFR artifact in the raw store into ``store``. No network.

    Provisions, versions, observations and change events are a function of the
    raw artifacts and the parser, so an empty store ends up with the same version
    IDs as the one the artifacts were first ingested into. Assertions and review
    decisions are human records and cannot be rebuilt this way. Replaying into a
    store that already holds the same data changes nothing.

    Replaying with a newer parser into a store that holds the artifacts records
    the new paragraph structure beside the old one (``versions_restructured``)
    and touches nothing else. If the newer parser reads different text, that
    artifact is reported as a problem and left alone.
    """
    out = {"snapshots": 0, "change_logs": 0, "new_versions": 0, "new_events": 0, "skipped": 0, "problems": [],
           "reparsed_snapshots": 0, "versions_restructured": [], "part_headings_added": 0, "title_names_added": 0}
    for record in raw.manifest():
        sha, url = record.get("artifact_sha256"), record.get("source_url") or ""
        if not sha or record.get("source_id") != ecfr.SOURCE_ID:
            continue
        full, log = _FULL_URL.search(url), _LOG_URL.search(url)
        try:
            data = raw.get(sha)
            if full:
                day, title, _part = full.groups()
                parsed = ecfr_xml.parse(data, title=int(title))
                stats = store.record_snapshot(
                    parsed, artifact_sha256=sha, source_id=ecfr.SOURCE_ID, snapshot_date=day,
                    snapshot_basis=record.get("source_version_basis") or "ecfr_point_in_time_request",
                    recorded_at=record["retrieved_at"])
                out["snapshots"] += 1
                out["new_versions"] += stats["new_versions"]
                out["reparsed_snapshots"] += bool(stats.get("reparsed"))
                out["versions_restructured"] += stats.get("structures_changed", [])
                out["part_headings_added"] += stats.get("headings_backfilled", 0)
            elif log:
                rows = json.loads(data.decode("utf-8"))["content_versions"]
                stats = reconcile.record_change_events(store, rows, title=log.group(1), part=log.group(2),
                                                       artifact_sha256=sha, source_id=ecfr.SOURCE_ID,
                                                       recorded_at=record["retrieved_at"])
                out["change_logs"] += 1
                out["new_events"] += stats["new_events"]
            elif url == ecfr.titles_url():
                out["title_names_added"] += record_title_names(store, data, artifact_sha256=sha, recorded_at=record["retrieved_at"])
            else:
                out["skipped"] += 1
        except Exception as exc:  # report and continue: one bad artifact must not hide the rest
            out["problems"].append(f"{sha[:12]} {url}: {exc}")
    return out
