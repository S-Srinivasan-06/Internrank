"""Outbound HTTP for every live source: timeouts, retries with jitter, a circuit breaker per source, and counters.

Why each piece exists:
- retries with full jitter: job boards occasionally answer 5xx or time out; a second try usually works, and jitter
  stops several boards from being retried in lockstep.
- circuit breaker (also the negative cache): a board that keeps failing is skipped for a cool-down that doubles each
  time (1 min, 2, 4 ... capped at 1 h), so one dead board never slows every search.
- counters: per-source successes, failures, latency and breaker state, shown on the Status panel and /api/sources/health.
"""
from __future__ import annotations

import random
import threading
import time
from collections import deque

import httpx

RETRY_STATUSES = {429, 500, 502, 503, 504}


class SourceOpen(Exception):
    """Raised instead of calling a source whose breaker is open."""


class Breaker:
    def __init__(self, threshold: int = 3, base_cooldown: float = 60, max_cooldown: float = 3600):
        self.threshold, self.base, self.max = threshold, base_cooldown, max_cooldown
        self.failures = 0
        self.opened_until = 0.0
        self.trips = 0

    def allow(self, now: float) -> bool:
        return now >= self.opened_until          # after the cool-down one call is let through (half-open)

    def success(self):
        self.failures, self.trips = 0, 0

    def failure(self, now: float):
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_until = now + min(self.max, self.base * 2 ** self.trips)
            self.trips += 1
            self.failures = 0

    @property
    def state(self) -> str:
        return "open" if time.time() < self.opened_until else "closed"


class SourceStats:
    def __init__(self):
        self.ok = self.fail = self.not_modified = self.http_503 = 0
        self.latencies: deque[float] = deque(maxlen=50)
        self.last_error: str | None = None
        self.last_ok_at: float | None = None
        self.breaker = Breaker()

    def snapshot(self) -> dict:
        lat = sorted(self.latencies)
        p = lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))] * 1000) if lat else None
        total = self.ok + self.fail
        return {"ok": self.ok, "failed": self.fail, "not_modified": self.not_modified, "http_503": self.http_503,
                "success_rate": round(self.ok / total, 3) if total else None,
                "latency_ms_p50": p(0.5), "latency_ms_p95": p(0.95), "last_error": self.last_error,
                "last_ok_at": self.last_ok_at, "breaker": self.breaker.state,
                "retry_after_s": max(0, round(self.breaker.opened_until - time.time())) or None}


_stats: dict[str, SourceStats] = {}
_lock = threading.Lock()


def stats(source: str) -> SourceStats:
    with _lock:
        return _stats.setdefault(source, SourceStats())


def all_stats() -> dict[str, dict]:
    with _lock:
        return {k: v.snapshot() for k, v in sorted(_stats.items())}


def reset():
    with _lock:
        _stats.clear()


def get(client: httpx.Client, source: str, url: str, **kw) -> httpx.Response:
    return request(client, "GET", source, url, **kw)


def post(client: httpx.Client, source: str, url: str, **kw) -> httpx.Response:
    return request(client, "POST", source, url, **kw)


def request(client: httpx.Client, method: str, source: str, url: str, *, retries: int = 2, base_delay: float = 0.5,
            sleep=None, **kw) -> httpx.Response:
    """A request through the source's breaker, retrying timeouts and retryable statuses with full jitter.
    A 404 or other 4xx is an answer, not an outage: returned without retry and without tripping the breaker.
    Never put secrets in the URL: error messages (and the Status panel) include it. Send keys as headers."""
    sleep = sleep or time.sleep
    st = stats(source)
    now = time.time()
    if not st.breaker.allow(now):
        raise SourceOpen(f"skipped for {round(st.breaker.opened_until - now)}s after repeated failures")
    last: Exception | None = None
    for attempt in range(retries + 1):
        t0 = time.perf_counter()
        try:
            r = client.request(method, url, **kw)
            if r.status_code not in RETRY_STATUSES:
                st.latencies.append(time.perf_counter() - t0)
                if r.status_code < 500:
                    st.ok += 1
                    st.not_modified += r.status_code == 304
                    st.last_ok_at = time.time()
                    st.breaker.success()
                return r
            st.http_503 += r.status_code == 503
            last = httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            last = e
        if attempt < retries:
            sleep(random.uniform(0, base_delay * 2 ** attempt))     # full jitter
    st.fail += 1
    st.last_error = f"{type(last).__name__}: {str(last)[:160]}"
    st.breaker.failure(time.time())
    raise last
