"""Read-only JSON API over the canonical store (standard library only).

GET only. It serves provisions as observed, their history and diffs, change
events, lexical search and *approved* assertions. Candidate, reviewed, rejected
and disputed assertions are never served: the review queue is not an endpoint.
There is no authentication, so it binds to localhost by default and is meant
for local use; it is not a production service.

Provision IDs contain slashes, so they are passed as the ``id`` query parameter.
"""
from __future__ import annotations

import json
import sqlite3
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import ids, reconcile, search
from .review import ReviewWorkflow
from .store import CanonicalStore, StoreError

DISCLAIMER = ("Research prototype. Observations of ingested sources, not legal advice and not a statement of what is "
              "in force. Observation dates are not effective dates. Only approved assertions are served.")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _one(params: dict, name: str, required: bool = True):
    values = params.get(name)
    if not values:
        if required:
            raise ApiError(400, f"missing query parameter: {name}")
        return None
    if len(values) > 1:
        raise ApiError(400, f"query parameter given more than once: {name}")
    return values[0]


def handle(workdir, path: str, params: dict):
    """Route one GET. Returns the response payload; raises ApiError for client errors."""
    workdir = Path(workdir)
    if path == "/health":
        return {"status": "ok"}
    db = workdir / "canonical.sqlite"
    if not db.exists():
        raise ApiError(503, "no canonical store in the working directory")
    with CanonicalStore(db) as store:
        try:
            if path == "/v1/provisions":
                part = _one(params, "part", required=False)
                sql, args = "SELECT id, kind, citation, parent_id FROM provisions", []
                if part:
                    sql, args = sql + " WHERE id=? OR parent_id=?", [part, part]
                return [dict(r) for r in store.con.execute(sql + " ORDER BY id", args)]
            if path == "/v1/provision":
                pid = _one(params, "id")
                if not store.con.execute("SELECT 1 FROM provisions WHERE id=?", (pid,)).fetchone():
                    raise ApiError(404, "provision has never been observed in any ingested source")
                # Default to today, so the answer carries the caveat that the latest snapshot may be stale.
                day = _one(params, "as_of", required=False) or datetime.now(timezone.utc).date().isoformat()
                return store.as_of(pid, day)
            if path == "/v1/history":
                history = store.history(_one(params, "id"))
                if not history:
                    raise ApiError(404, "provision has never been observed in any ingested source")
                return history
            if path == "/v1/diff":
                return store.diff(_one(params, "from"), _one(params, "to"), _one(params, "part", required=False))
            if path == "/v1/changes":
                return reconcile.change_events(store, _one(params, "part"))
            if path == "/v1/assertions/approved":
                return ReviewWorkflow(store).approved(as_of=_one(params, "as_of", required=False))
            if path == "/v1/search":
                try:
                    limit = int(_one(params, "limit", required=False) or 10)
                    return search.search(workdir / "search.sqlite", _one(params, "q"),
                                         part_id=_one(params, "part", required=False),
                                         all_versions=_one(params, "all_versions", required=False) in ("1", "true"),
                                         limit=limit)
                except (search.SearchError, ValueError) as exc:
                    raise ApiError(400, str(exc)) from None
        except (StoreError, ids.IdentifierError) as exc:
            raise ApiError(400, str(exc)) from None
    raise ApiError(404, "unknown endpoint")


def make_handler(workdir):
    class Handler(BaseHTTPRequestHandler):
        server_version = "regkg-readonly/0.3"

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802 (name fixed by http.server)
            parsed = urllib.parse.urlparse(self.path)
            try:
                data = handle(workdir, parsed.path, urllib.parse.parse_qs(parsed.query))
                self._send(200, {"data": data, "disclaimer": DISCLAIMER})
            except ApiError as exc:
                self._send(exc.status, {"error": str(exc), "disclaimer": DISCLAIMER})
            except sqlite3.Error:
                self._send(500, {"error": "store error", "disclaimer": DISCLAIMER})

        def _refuse(self):
            self.send_response(405)
            self.send_header("Allow", "GET")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_POST = do_PUT = do_PATCH = do_DELETE = _refuse  # noqa: N815

        def log_message(self, format, *args):  # quiet by default
            return
    return Handler


def serve(workdir, host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(workdir))
