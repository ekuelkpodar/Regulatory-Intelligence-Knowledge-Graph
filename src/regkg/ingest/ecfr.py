"""eCFR adapter: discover, fetch, normalize, checkpoint, health_check.

The eCFR is an editorial compilation, not an official legal edition of the CFR.
A snapshot date is the point-in-time date the eCFR was asked for; it is recorded
as an observation date and is never promoted to an effective date. The date on
which the eCFR shows an amendment can differ from the effective date published
in the Federal Register for the same change.

Live calls happen only through an explicitly constructed HttpClient; everything
else works on local bytes.
"""
from __future__ import annotations

import json
from datetime import date
import urllib.parse

from ..normalize import ecfr_xml
from ..storage.raw import RawStore
from .http import FetchError, HttpClient

SOURCE_ID = "ecfr_versioner_v1"
FIXTURE_SOURCE_ID = "synthetic_fixture"
BASE = "https://www.ecfr.gov/api/versioner/v1"


def full_url(title, snapshot_date: str, part=None) -> str:
    url = f"{BASE}/full/{snapshot_date}/title-{int(title)}.xml"
    return url + ("?" + urllib.parse.urlencode({"part": str(part)}) if part else "")


def versions_url(title, part) -> str:
    return f"{BASE}/versions/title-{int(title)}.json?" + urllib.parse.urlencode({"part": str(part)})


def health_check(client: HttpClient) -> dict:
    url = f"{BASE}/titles.json"
    try:
        status, _headers, body = client.get(url)
        titles = json.loads(body.decode("utf-8"))["titles"]
        return {"source_id": SOURCE_ID, "ok": True, "http_status": status, "titles": len(titles), "url": url}
    except (FetchError, ValueError, KeyError) as exc:
        return {"source_id": SOURCE_ID, "ok": False, "error": str(exc), "url": url}


def fetch_change_log(client: HttpClient, raw: RawStore, title, part) -> tuple:
    """Fetch the source's change log for a part. Returns (rows, raw manifest record)."""
    url = versions_url(title, part)
    status, headers, body = client.get(url)
    try:
        rows = json.loads(body.decode("utf-8")).get("content_versions")
        if not isinstance(rows, list):
            raise ValueError("no 'content_versions' list")
    except (ValueError, UnicodeDecodeError, AttributeError) as exc:
        raw.quarantine(body, reason=f"unexpected versions response: {exc}", source_id=SOURCE_ID, source_url=url)
        raise ValueError(f"unexpected versions response shape: {exc}") from exc
    record = raw.put(body, source_id=SOURCE_ID, source_url=url, http_status=status, retrieval_method="http_get",
                     content_type=_content_type(headers))
    return rows, record


def titles_url() -> str:
    return f"{BASE}/titles.json"


def fetch_up_to_date(client: HttpClient, raw: RawStore, title) -> str:
    """The latest date the source says a title is current to: the newest date it can be asked for."""
    url = titles_url()
    status, headers, body = client.get(url)
    try:
        rows = json.loads(body.decode("utf-8"))["titles"]
        day = next(r for r in rows if int(r["number"]) == int(title))["up_to_date_as_of"]
        date.fromisoformat(day)
    except (ValueError, UnicodeDecodeError, KeyError, TypeError, StopIteration) as exc:
        raw.quarantine(body, reason=f"unexpected titles response: {exc!r}", source_id=SOURCE_ID, source_url=url)
        raise ValueError(f"the titles list gives no usable date for title {title}") from exc
    raw.put(body, source_id=SOURCE_ID, source_url=url, http_status=status, retrieval_method="http_get",
            content_type=_content_type(headers))
    return day


def discover(client: HttpClient, raw: RawStore, title, part) -> list:
    """List the source's own change log rows for a part (staged metadata, unreviewed)."""
    return fetch_change_log(client, raw, title, part)[0]


def fetch(client: HttpClient, title, part, snapshot_date: str) -> dict:
    """Fetch one part at one point-in-time date. Returns bytes plus retrieval metadata."""
    url = full_url(title, snapshot_date, part)
    status, headers, body = client.get(url, accept="application/xml")
    return {"data": body, "title": int(title), "source_url": url, "http_status": status, "content_type": _content_type(headers),
            "snapshot_date": snapshot_date, "snapshot_basis": "ecfr_point_in_time_request",
            "source_id": SOURCE_ID, "retrieval_method": "http_get"}


def normalize(data: bytes, *, raw: RawStore, store, snapshot_date: str, snapshot_basis: str, source_url: str,
              source_id: str = FIXTURE_SOURCE_ID, retrieval_method: str = "local_fixture", http_status=None,
              content_type=None, retrieved_at: str = None, recorded_at: str = None, title=None) -> dict:
    """Raw bytes -> immutable artifact -> parsed sections -> versioned observations.

    The bytes are parsed before anything is written. Input that fails to parse is
    quarantined and reported; it never reaches the raw store's object area or the
    canonical store.
    """
    try:
        parsed = ecfr_xml.parse(data, title=title)
    except ecfr_xml.ParseError as exc:
        info = raw.quarantine(data, reason=str(exc), source_id=source_id, source_url=source_url,
                              retrieved_at=retrieved_at)
        raw.record_failure(source_id=source_id, source_url=source_url, error=f"quarantined: {exc}",
                           retrieved_at=retrieved_at, http_status=http_status, retrieval_method=retrieval_method)
        return {"status": "quarantined", "reason": str(exc), "artifact_sha256": info["artifact_sha256"]}
    record = raw.put(data, source_id=source_id, source_url=source_url, retrieved_at=retrieved_at,
                     http_status=http_status, content_type=content_type, source_version=snapshot_date,
                     source_version_basis=snapshot_basis, retrieval_method=retrieval_method)
    stats = store.record_snapshot(parsed, artifact_sha256=record["artifact_sha256"], source_id=source_id,
                                  snapshot_date=snapshot_date, snapshot_basis=snapshot_basis, recorded_at=recorded_at)
    return {"status": "ingested", "artifact_sha256": record["artifact_sha256"], "snapshot_date": snapshot_date,
            "sections": len(parsed["sections"]), "parts": [p["id"] for p in parsed["parts"]],
            "warnings": parsed["warnings"], **stats}


def checkpoint(store, part_id: str) -> dict:
    """Where ingestion stands for a part: which snapshot dates are already recorded."""
    dates = [r[0] for r in store.con.execute(
        "SELECT DISTINCT snapshot_date FROM snapshot_coverage WHERE part_id=? ORDER BY 1", (part_id,))]
    return {"part_id": part_id, "snapshot_dates": dates, "latest": dates[-1] if dates else None}


def _content_type(headers: dict):
    return next((v for k, v in (headers or {}).items() if k.lower() == "content-type"), None)
