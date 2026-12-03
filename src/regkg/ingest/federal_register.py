"""Resumable staging of Federal Register publication metadata.

What this does: pages through the documents search for a publication-date range,
stores every raw response immutably, and upserts one staged record per document
number. What it does NOT do: ingest legal text, decide whether anything is in
force, map anything to an industry, or touch the curated graph. Everything it
writes is ``review_status = "staged"``.

Design points that come from observed API behaviour (see reports/ and
docs/RECONCILIATION_DESIGN.md):

* a single search cannot return more than RESULT_CAP documents and *silently*
  clamps its count at that cap, so the range is cut into windows and each
  window's expected count is taken from the separate facet endpoint;
* completeness is never assumed: the run reports ``complete`` only when every
  window finished and the number of distinct staged documents equals the
  independent expected count;
* a proposed rule is recorded as proposed. ``effective_on`` is copied verbatim
  (it may be null on rules and present on proposals) and is never used here to
  infer legal status.
"""
from __future__ import annotations

import hashlib
import json
import urllib.parse
from datetime import date, timedelta
from pathlib import Path

from ..storage.raw import RawStore, atomic_write
from .http import FetchError, HttpClient

SOURCE_ID = "federal_register_api_v1"
BASE = "https://www.federalregister.gov/api/v1"
RESULT_CAP = 10000          # observed hard cap per query (HTTP 400 beyond it; silent clamp at it)
MAX_PER_PAGE = 1000         # documented maximum
WINDOW_DAYS = 31
TYPE_CODES = ("RULE", "PRORULE", "NOTICE", "PRESDOCU")
DOCUMENT_CLASS = {"Rule": "final_rule", "Proposed Rule": "proposed_rule", "Notice": "notice",
                  "Presidential Document": "presidential_document"}
FIELDS = ("document_number", "title", "type", "action", "dates", "publication_date", "effective_on",
          "comments_close_on", "agencies", "cfr_references", "regulation_id_numbers", "docket_ids",
          "citation", "html_url", "correction_of", "corrections", "significant", "start_page", "end_page")
STAGER_VERSION = "2.1.0"     # 2.1.0 adds the page range, which pointer matching and follow-up review need


class StagingError(RuntimeError):
    pass


def _conditions(start: str, end: str, types, cfr=None) -> list:
    pairs = [("conditions[publication_date][gte]", start), ("conditions[publication_date][lte]", end)]
    pairs += [("conditions[type][]", t) for t in types]
    if cfr:
        pairs += [("conditions[cfr][title]", str(cfr[0])), ("conditions[cfr][part]", str(cfr[1]))]
    return pairs


def documents_url(start: str, end: str, types, page: int, per_page: int, cfr=None) -> str:
    pairs = [("per_page", str(per_page)), ("page", str(page)), ("order", "oldest")]
    pairs += _conditions(start, end, types, cfr) + [("fields[]", f) for f in FIELDS]
    return f"{BASE}/documents.json?" + urllib.parse.urlencode(pairs)


def facet_url(start: str, end: str, types, cfr=None) -> str:
    return f"{BASE}/documents/facets/daily?" + urllib.parse.urlencode(_conditions(start, end, types, cfr))


def windows(start: str, end: str, days: int = WINDOW_DAYS) -> list:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if last < first:
        raise StagingError("end date precedes start date")
    out = []
    while first <= last:
        stop = min(last, first + timedelta(days=days - 1))
        out.append((first.isoformat(), stop.isoformat()))
        first = stop + timedelta(days=1)
    return out


def classify(result: dict) -> dict:
    """Wrap one API result as a staged record. No legal status is inferred."""
    doc_class = DOCUMENT_CLASS.get(result.get("type"), "unknown")
    return {
        "document_number": result["document_number"],
        "document_class": doc_class,
        "is_proposed": doc_class == "proposed_rule",
        # Publication metadata is never, by itself, a statement of the law in force.
        "treat_as_effective_law": False,
        "reconciliation_status": "not_started" if doc_class == "final_rule" else "not_applicable",
        "review_status": "staged",
        "publication_date": result.get("publication_date"),
        "effective_on_as_published": result.get("effective_on"),   # may be null; unknown stays unknown
        "compliance_date": None,                                    # the API has no such field
        "source": result,
    }


class FederalRegisterStager:
    def __init__(self, out_dir, *, client: HttpClient = None, raw_store: RawStore = None):
        self.out_dir = Path(out_dir)
        self.client = client or HttpClient()
        self.raw = raw_store or RawStore(self.out_dir / "raw")

    # -- files ---------------------------------------------------------------
    def _run_dir(self, fingerprint: str) -> Path:
        return self.out_dir / "federal_register" / fingerprint

    @staticmethod
    def _load_json(path: Path, default):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    @staticmethod
    def _save_json(path: Path, value) -> None:
        atomic_write(path, (json.dumps(value, indent=1, sort_keys=True) + "\n").encode("utf-8"))

    @staticmethod
    def load_documents(path: Path) -> dict:
        docs = {}
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        record = json.loads(line)
                        docs[record["document_number"]] = record
        return docs

    @staticmethod
    def _save_documents(path: Path, docs: dict) -> None:
        body = "".join(json.dumps(docs[k], sort_keys=True) + "\n" for k in sorted(docs))
        atomic_write(path, body.encode("utf-8"))

    # -- network -------------------------------------------------------------
    def _get_json(self, url: str, *, kind: str, pagination=None):
        """GET, archive the raw bytes, then parse. Unexpected bodies are quarantined."""
        try:
            status, headers, body = self.client.get(url)
        except FetchError as exc:
            self.raw.record_failure(source_id=SOURCE_ID, source_url=url, error=str(exc), http_status=exc.status)
            raise
        content_type = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
        try:
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("top-level JSON value is not an object")
            if kind == "documents" and "count" not in payload:
                raise ValueError("response has no 'count'")
            if kind == "documents" and payload["count"] and not isinstance(payload.get("results"), list):
                raise ValueError("non-zero count without a 'results' list")
        except (ValueError, UnicodeDecodeError) as exc:
            self.raw.quarantine(body, reason=f"unexpected {kind} response: {exc}", source_id=SOURCE_ID, source_url=url)
            raise StagingError(f"unexpected {kind} response from {url}: {exc}") from exc
        record = self.raw.put(body, source_id=SOURCE_ID, source_url=url, http_status=status,
                              content_type=content_type, retrieval_method="http_get", pagination=pagination)
        return payload, record["artifact_sha256"]

    def _expected(self, start: str, end: str, types, cfr=None) -> int:
        payload, _sha = self._get_json(facet_url(start, end, types, cfr), kind="facet")
        try:
            return sum(int(v["count"]) for v in payload.values())
        except (TypeError, KeyError, ValueError) as exc:
            raise StagingError(f"unexpected facet response shape: {exc}") from exc

    # -- main entry ----------------------------------------------------------
    def stage(self, start: str, end: str, *, types=("RULE", "PRORULE"), per_page: int = 200,
              max_pages: int = 30, cfr=None, window_days: int = WINDOW_DAYS) -> dict:
        """Stage the range; safe to re-run. Returns the status report (also written to status.json).

        ``cfr=(title, part)`` narrows the search to documents the API lists under that
        CFR part. The narrowing is the API's own; it is only as complete as the API's
        ``cfr_references`` indexing. ``window_days`` can be widened for such narrow
        searches; a window above the result cap is still split.
        """
        types = tuple(sorted(set(types)))
        if not types or any(t not in TYPE_CODES for t in types):
            raise StagingError(f"types must be drawn from {TYPE_CODES}")
        if not 1 <= per_page <= MAX_PER_PAGE:
            raise StagingError(f"per_page must be between 1 and {MAX_PER_PAGE}")
        if window_days < 1:
            raise StagingError("window_days must be at least 1")
        query = {"start": start, "end": end, "types": list(types), "per_page": per_page,
                 "fields": list(FIELDS), "stager_version": STAGER_VERSION}
        if cfr is not None:
            try:
                cfr = (int(cfr[0]), str(cfr[1]).strip())
                if len(cfr[1]) == 0 or not cfr[1].isalnum():
                    raise ValueError
            except (TypeError, ValueError, IndexError):
                raise StagingError("cfr must be (title, part)") from None
            query["cfr"] = {"title": cfr[0], "part": cfr[1]}
        if window_days != WINDOW_DAYS:
            query["window_days"] = window_days
        fingerprint = hashlib.sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()[:16]
        run_dir = self._run_dir(fingerprint)
        ck_path, docs_path = run_dir / "checkpoint.json", run_dir / "documents.jsonl"
        checkpoint = self._load_json(ck_path, None)
        if checkpoint is None:
            checkpoint = {"query": query, "windows": [
                {"start": a, "end": b, "status": "pending", "expected": None, "next_page": 1, "staged": []}
                for a, b in windows(start, end, window_days)]}
            self._save_json(ck_path, checkpoint)
        elif checkpoint["query"] != query:
            raise StagingError("checkpoint does not match this query")
        docs = self.load_documents(docs_path)
        pages_used, problems = 0, []

        index = 0
        while index < len(checkpoint["windows"]):
            window = checkpoint["windows"][index]
            index += 1
            if window["status"] == "complete":
                continue
            try:
                if window["expected"] is None:
                    window["expected"] = self._expected(window["start"], window["end"], types, cfr)
                    self._save_json(ck_path, checkpoint)
                if window["expected"] > RESULT_CAP:
                    if window["start"] == window["end"]:
                        window["status"] = "failed"
                        problems.append(f"{window['start']}: {window['expected']} documents in one day exceeds the "
                                        f"{RESULT_CAP} result cap; narrow the document types")
                        self._save_json(ck_path, checkpoint)
                        continue
                    a, b = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
                    mid = a + (b - a) // 2
                    halves = [{"start": s, "end": e, "status": "pending", "expected": None, "next_page": 1, "staged": []}
                              for s, e in ((a.isoformat(), mid.isoformat()),
                                           ((mid + timedelta(days=1)).isoformat(), b.isoformat()))]
                    checkpoint["windows"][index - 1:index] = halves
                    index -= 1
                    self._save_json(ck_path, checkpoint)
                    continue
                while len(set(window["staged"])) < window["expected"] or window["next_page"] == 1:
                    if pages_used >= max_pages:
                        problems.append(f"page budget of {max_pages} exhausted; re-run to resume")
                        raise _Stop()
                    page = window["next_page"]
                    url = documents_url(window["start"], window["end"], types, page, per_page, cfr)
                    payload, sha = self._get_json(url, kind="documents", pagination={"page": page, "per_page": per_page})
                    pages_used += 1
                    results = payload.get("results") or []
                    for result in results:
                        if not isinstance(result, dict) or not result.get("document_number"):
                            raise StagingError(f"result without a document_number in {url}")
                        record = classify(result)
                        record["raw_artifact_sha256"] = sha
                        docs[record["document_number"]] = record
                        if record["document_number"] not in window["staged"]:
                            window["staged"].append(record["document_number"])
                    window["next_page"] = page + 1
                    # documents first, checkpoint second: a crash between the two only causes a harmless refetch
                    self._save_documents(docs_path, docs)
                    self._save_json(ck_path, checkpoint)
                    if not results:
                        break
                if len(set(window["staged"])) == window["expected"]:
                    window["status"] = "complete"
                else:
                    window["status"] = "count_mismatch"
                    problems.append(f"{window['start']}..{window['end']}: staged {len(set(window['staged']))} "
                                    f"documents but the facet count was {window['expected']}")
                self._save_json(ck_path, checkpoint)
            except _Stop:
                break
            except (FetchError, StagingError) as exc:
                window["status"] = "failed" if window["status"] != "complete" else window["status"]
                problems.append(f"{window['start']}..{window['end']}: {exc}")
                self._save_json(ck_path, checkpoint)
                break

        for window in checkpoint["windows"]:
            if window["status"] in ("failed", "count_mismatch"):
                # allow the next run to retry from scratch for this window
                window.update(status="pending", next_page=1, expected=None)
        self._save_json(ck_path, checkpoint)

        expected_known = [w["expected"] for w in checkpoint["windows"] if w["status"] == "complete"]
        all_complete = all(w["status"] == "complete" for w in checkpoint["windows"])
        staged_ids = {d for w in checkpoint["windows"] for d in w["staged"]}
        report = {
            "source_id": SOURCE_ID, "query": query, "run_fingerprint": fingerprint,
            "completeness": "complete" if all_complete and not problems else "incomplete",
            "windows_total": len(checkpoint["windows"]),
            "windows_complete": sum(w["status"] == "complete" for w in checkpoint["windows"]),
            "expected_documents": sum(expected_known) if all_complete else None,
            "staged_documents": len(staged_ids),
            "proposed_rules_staged": sum(1 for d in staged_ids if docs[d]["is_proposed"]),
            "pages_fetched_this_run": pages_used,
            "problems": problems,
            "review_status": "staged",
            "note": "Publication metadata only. Not legal text and not evidence that any rule is in force.",
            "documents_path": str(docs_path), "checkpoint_path": str(ck_path),
        }
        self._save_json(run_dir / "status.json", report)
        return report

    def health_check(self) -> dict:
        """One cheap request; reports success or failure explicitly."""
        today = date.today().isoformat()
        url = facet_url(today, today, ("RULE",))
        try:
            status, _headers, body = self.client.get(url)
            json.loads(body.decode("utf-8"))
            return {"source_id": SOURCE_ID, "ok": True, "http_status": status, "url": url}
        except (FetchError, ValueError) as exc:
            return {"source_id": SOURCE_ID, "ok": False, "error": str(exc), "url": url}


class _Stop(Exception):
    pass
