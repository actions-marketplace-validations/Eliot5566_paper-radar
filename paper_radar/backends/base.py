"""What every judge shares: the interface, the error type, pacing, and one HTTP client.

A backend builds a request and reads a reply. Everything between the two (rate limiting,
retries, which statuses are fatal, recording usage for failed attempts) is `Transport`,
so a retry rule is written, and fixed, once.
"""

from __future__ import annotations

import http.client
import json
import random
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Protocol

from ..http import USER_AGENT
from ..models import JevResult
from ..usage import response_usage

FATAL_STATUSES = {400, 401, 402, 403, 404, 422}
RETRYABLE_STATUSES = {408, 409, 429, 500, 502, 503, 504, 529}


class JevError(RuntimeError):
    def __init__(self, message: str, *, fatal: bool = False, status: int | None = None):
        super().__init__(message)
        self.fatal = fatal
        self.status = status
        self.request_usage: list[dict[str, Any]] = []
        # Set when a fatal error stops a run part-way: the decisions already paid for.
        self.partial: list[Any] = []


class Backend(Protocol):
    name: str
    model: str

    def decide(self, state: Any, questions: dict[str, dict[str, Any]]) -> JevResult: ...


class RateLimiter:
    """Spaces requests evenly to stay under the per-minute limit (TypeSafe: 1,200 req/min)."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / per_minute
        self._lock = threading.Lock()
        self._next = time.monotonic()

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self.interval
        if wait > 0:
            time.sleep(wait)


def _retry_after(headers: Any) -> float | None:
    if headers is None:
        return None
    ms = headers.get("retry-after-ms")
    if ms:
        try:
            return min(float(ms) / 1000.0, 60.0)
        except ValueError:
            pass
    seconds = headers.get("retry-after")
    if seconds:
        try:
            return min(float(seconds), 60.0)
        except ValueError:
            return None
    return None


def _backoff(attempt: int) -> float:
    return min(0.5 * 2**attempt, 8.0) * (1 - random.random() * 0.25)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Transport:
    """JSON over HTTP with the retry rules every provider gets (stdlib urllib only)."""

    def __init__(
        self,
        *,
        name: str,
        headers: dict[str, str],
        timeout: float,
        max_retries: int,
        limiter: RateLimiter,
        sleep: Callable[[float], None] | None = None,
    ):
        self.name = name
        self.timeout = timeout
        self.max_retries = max_retries
        self.limiter = limiter
        self._sleep = sleep or time.sleep
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            **headers,
        }

    def request(
        self,
        url: str,
        payload: Any = None,
        *,
        method: str = "POST",
        records: list[dict[str, Any]] | None = None,
        paced: bool = True,
        raw: bool = False,
        timeout: float | None = None,
        label: str = "",
    ) -> Any:
        """Send one request, retrying what is worth retrying; raise JevError otherwise.

        Every failed attempt adds an unknown-usage entry to `records`: it may have been
        billed, and the audit must not claim it was free. Recording a successful reply is
        left to the caller, because each provider reports usage in its own shape.
        """
        name = f"{self.name} {label}".strip()
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        attempt = 0
        while True:
            if paced:
                self.limiter.acquire()
            request = urllib.request.Request(url, data=body, method=method, headers=self._headers)
            try:
                with urllib.request.urlopen(request, timeout=timeout or self.timeout) as response:
                    content = response.read()
                return content.decode("utf-8") if raw else json.loads(content)
            except urllib.error.HTTPError as error:
                if records is not None:
                    records.append(response_usage({}))
                try:
                    detail = error.read()[:300].decode("utf-8", errors="replace")
                except (OSError, http.client.HTTPException):
                    detail = "(error body unreadable)"
                message = f"{name} HTTP {error.code}: {detail}"
                if error.code in FATAL_STATUSES:
                    raise JevError(message, fatal=True, status=error.code) from None
                if error.code not in RETRYABLE_STATUSES or attempt >= self.max_retries:
                    raise JevError(message, status=error.code) from None
                delay = _retry_after(error.headers) or _backoff(attempt)
            except (OSError, http.client.HTTPException, ValueError) as error:
                # OSError covers URLError, timeouts and resets. HTTPException is a reply cut
                # off half-way (IncompleteRead), ValueError one that is not JSON or UTF-8.
                if records is not None:
                    records.append(response_usage({}))
                if attempt >= self.max_retries:
                    raise JevError(f"{name} request failed: {error}") from None
                delay = _backoff(attempt)
            attempt += 1
            self._sleep(delay)


class HTTPJudge:
    """Base for backends that make one audited HTTP call (or a few) per paper."""

    name = ""
    model = ""

    def decide(self, state: Any, questions: dict[str, dict[str, Any]]) -> JevResult:
        records: list[dict[str, Any]] = []
        try:
            result = self._decide(state, questions, records)
        except JevError as error:
            error.request_usage = records or [response_usage({})]
            raise
        return audited(result, records)

    def _decide(
        self, state: Any, questions: dict[str, dict[str, Any]], records: list[dict[str, Any]]
    ) -> JevResult:
        raise NotImplementedError


def audited(result: JevResult, records: list[dict[str, Any]]) -> JevResult:
    """Attach every attempt's usage, so a repaired answer counts both requests."""
    result.request_usage = records
    result.input_tokens = sum(r.get("input_tokens") or 0 for r in records)
    return result
