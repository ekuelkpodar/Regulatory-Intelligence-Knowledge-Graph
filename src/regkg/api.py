"""Read-only JSON API over the canonical store (standard library only).

GET only. It serves provisions as observed, their history and diffs, change
events, lexical search and *approved* assertions.

Two modes:

* **Open** (no tokens configured): no authentication, loopback addresses only,
  and requests must carry a loopback ``Host`` header. Unapproved assertions are
  not served at all.
* **Token** (``Tokens`` configured): every ``/v1`` request needs
  ``Authorization: Bearer <token>``. A reader token sees what open mode serves.
  A reviewer token also sees ``/v1/review/queue``, the unapproved assertions
  awaiting a decision, in a response labelled as unapproved. Decisions are still
  recorded with the ``decide`` command; the API never writes.

Tokens are shared secrets read from the environment or a file, never from the
command line. This is access control for a small pilot, not a production
identity system: no users, no expiry, no rate limiting, and no TLS of its own.

Provision IDs contain slashes, so they are passed as the ``id`` query parameter.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import sqlite3
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import ids, links, reconcile, search
from .review import ReviewWorkflow
from .store import CanonicalStore, StoreError

DISCLAIMER = ("Research prototype. Observations of ingested sources, not legal advice and not a statement of what is "
              "in force. Observation dates are not effective dates. Unapproved assertions are served only to an "
              "authenticated reviewer, labelled as unapproved.")


QUEUE_NOTICE = ("UNAPPROVED. These are candidates awaiting review, produced by pattern matching or proposed by an "
                "analyst. They are not verified duties and must not be shown as such.")
MIN_TOKEN_LENGTH = 32
ROLES = ("reader", "reviewer")
ENV_VARS = {"reader": "REGKG_API_READER_TOKEN", "reviewer": "REGKG_API_REVIEWER_TOKEN"}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Tokens:
    """Shared-secret bearer tokens, held as SHA-256 digests and compared in constant time."""

    def __init__(self, tokens: dict):
        unknown = set(tokens) - set(ROLES)
        if unknown or not tokens:
            raise ValueError(f"tokens must be given for roles among {ROLES}")
        for role, token in tokens.items():
            if not isinstance(token, str) or len(token) < MIN_TOKEN_LENGTH or token != token.strip():
                raise ValueError(f"{role} token must be at least {MIN_TOKEN_LENGTH} characters with no surrounding space")
        if len(set(tokens.values())) != len(tokens):
            raise ValueError("each role needs its own token")
        self._digests = {role: hashlib.sha256(token.encode()).digest() for role, token in tokens.items()}

    @classmethod
    def from_environment(cls, env=None, token_file=None):
        """Read tokens from a JSON file ({"reader": ..., "reviewer": ...}) or the environment. None when neither is set."""
        if token_file:
            path = Path(token_file)
            if os.name == "posix" and path.stat().st_mode & 0o077:
                raise ValueError(f"{path} is readable by other users; restrict it to its owner (chmod 600)")
            return cls(json.loads(path.read_text(encoding="utf-8")))
        env = os.environ if env is None else env
        found = {role: env[name] for role, name in ENV_VARS.items() if env.get(name)}
        return cls(found) if found else None

    def role_for(self, authorization) -> str:
        """Role for an Authorization header value, or None. Every configured token is compared, whichever matches."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        digest, matched = hashlib.sha256(token.strip().encode()).digest(), None
        for role, expected in self._digests.items():
            if hmac.compare_digest(digest, expected):
                matched = role
        return matched


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _host_only(header: str) -> str:
    header = (header or "").strip()
    if header.startswith("["):
        return header[1:].split("]", 1)[0]
    return header.rsplit(":", 1)[0] if ":" in header else header


def _one(params: dict, name: str, required: bool = True):
    values = params.get(name)
    if not values:
        if required:
            raise ApiError(400, f"missing query parameter: {name}")
        return None
    if len(values) > 1:
        raise ApiError(400, f"query parameter given more than once: {name}")
    return values[0]


def handle(workdir, path: str, params: dict, role: str = "reader"):
    """Route one GET. Returns the response payload; raises ApiError for client errors.

    ``role`` is what the caller has been authenticated as. Only 'reviewer' reaches
    the review queue; to everyone else that path does not exist.
    """
    workdir = Path(workdir)
    if path == "/health":
        return {"status": "ok"}
    if role not in ROLES:
        raise ApiError(403, "forbidden")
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
                return links.as_of(store, ReviewWorkflow(store), pid, day)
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
            if path == "/v1/review/queue" and role == "reviewer":
                return {"review_state": "unapproved", "notice": QUEUE_NOTICE, "items": ReviewWorkflow(store).queue()}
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


def make_handler(workdir, tokens: Tokens = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "regkg-readonly/0.4"

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Bearer realm="regkg"')
            self.end_headers()
            self.wfile.write(body)

        def _role(self, path: str) -> str:
            if tokens is None:
                # Open mode is for the local machine. A page on another site can make a browser send
                # requests here under a name it controls (DNS rebinding); the Host header gives that away.
                if not is_loopback(_host_only(self.headers.get("Host"))):
                    raise ApiError(403, "open mode answers requests addressed to a loopback host only")
                return "reader"
            if path == "/health":
                return "reader"
            role = tokens.role_for(self.headers.get("Authorization"))
            if role is None:
                raise ApiError(401, "a valid bearer token is required")
            return role

        def do_GET(self):  # noqa: N802 (name fixed by http.server)
            parsed = urllib.parse.urlparse(self.path)
            try:
                data = handle(workdir, parsed.path, urllib.parse.parse_qs(parsed.query), self._role(parsed.path))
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


def serve(workdir, host: str = "127.0.0.1", port: int = 8000, tokens: Tokens = None) -> ThreadingHTTPServer:
    """Build the server. Without tokens it refuses any address that is not loopback."""
    if tokens is None and not is_loopback(host):
        raise ValueError("refusing to serve without authentication on a non-loopback address; configure tokens")
    return ThreadingHTTPServer((host, port), make_handler(workdir, tokens))
