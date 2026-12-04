"""Small HTTP GET client with bounded retries, backoff and an injectable transport.

The transport is a callable ``(url, headers, timeout) -> (status, headers, body)``
so tests never touch the network. The default transport uses urllib and does
NOT follow redirects: official endpoints redirect automated clients to an
interstitial page, and saving that page as if it were content would be a silent
data-quality failure.
"""
from __future__ import annotations

import gzip
import random
import time
import urllib.error
import urllib.request

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
USER_AGENT = "regkg-research-prototype/0.2 (regulatory research; contact via repository)"


class FetchError(RuntimeError):
    def __init__(self, message, *, status=None, attempts=0, retryable=False):
        super().__init__(message)
        self.status, self.attempts, self.retryable = status, attempts, retryable


class RequestBudgetExceeded(FetchError):
    """The client's own cap on requests was reached. Nothing was sent; a re-run with a fresh client resumes."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def urllib_transport(url, headers, timeout):
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers=headers)
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read()
            if response.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return response.status, dict(response.headers.items()), body
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read() or b""


class HttpClient:
    def __init__(self, transport=urllib_transport, *, max_attempts: int = 4, base_delay: float = 1.0,
                 max_delay: float = 60.0, max_retry_after: float = 120.0, timeout: float = 30.0,
                 min_interval: float = 0.5, sleep=time.sleep, rng=None, clock=time.monotonic,
                 max_requests: int = None):
        self.transport, self.max_attempts = transport, max_attempts
        self.base_delay, self.max_delay, self.max_retry_after = base_delay, max_delay, max_retry_after
        self.timeout, self.min_interval = timeout, min_interval
        self.sleep, self.rng, self.clock = sleep, rng or random.Random(), clock
        self._last_request = None
        self.max_requests = max_requests      # a cap on attempts sent, retries included; None means no cap
        self.requests_sent, self.bytes_received = 0, 0
        self.log = []  # one entry per attempt: (url, status_or_error)

    def _backoff(self, attempt: int, headers: dict) -> float:
        retry_after = None
        for key, value in (headers or {}).items():
            if key.lower() == "retry-after":
                try:
                    retry_after = float(value)
                except ValueError:
                    retry_after = None
        if retry_after is not None:
            if retry_after > self.max_retry_after:
                # e.g. a quota reset hours away: stop instead of sleeping the run away
                raise FetchError(f"server asked to wait {retry_after:.0f}s, above the {self.max_retry_after:.0f}s ceiling",
                                 status=429, attempts=attempt, retryable=True)
            return retry_after
        ceiling = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
        return self.rng.uniform(0, ceiling)  # full jitter

    def get(self, url: str, *, accept: str = "application/json") -> tuple:
        """Return (status, headers, body) for a 200 response; raise FetchError otherwise."""
        headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "gzip"}
        last = None
        for attempt in range(1, self.max_attempts + 1):
            if self._last_request is not None and self.min_interval:
                wait = self.min_interval - (self.clock() - self._last_request)
                if wait > 0:
                    self.sleep(wait)
            if self.max_requests is not None and self.requests_sent >= self.max_requests:
                raise RequestBudgetExceeded(f"request budget of {self.max_requests} reached; nothing was sent for {url}",
                                            attempts=attempt - 1)
            self._last_request = self.clock()
            self.requests_sent += 1
            try:
                status, resp_headers, body = self.transport(url, headers, self.timeout)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                self.log.append((url, f"error: {exc}"))
                last = FetchError(f"transport error: {exc}", attempts=attempt, retryable=True)
                if attempt < self.max_attempts:
                    self.sleep(self._backoff(attempt, {}))
                continue
            self.log.append((url, status))
            self.bytes_received += len(body or b"")
            if status == 200:
                return status, resp_headers, body
            if 300 <= status < 400:
                raise FetchError(f"redirect ({status}) not followed: automated access may be blocked",
                                 status=status, attempts=attempt)
            last = FetchError(f"HTTP {status}", status=status, attempts=attempt, retryable=status in RETRYABLE_STATUS)
            if status not in RETRYABLE_STATUS:
                raise last
            if attempt < self.max_attempts:
                self.sleep(self._backoff(attempt, resp_headers))
        raise last
