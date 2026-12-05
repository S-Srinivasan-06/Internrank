"""Observability and traffic control: JSON logs with request IDs, per-route latency, token-bucket rate limits.

- Every request gets an id (the caller's X-Request-ID if it is sane, else a new one). It is returned in the
  response header and written on every log line, so one agent call can be traced through the logs.
- Logs are one JSON object per line on stdout: easy to grep now, easy to ship to a log store later.
- Rate limits protect the two endpoints that cost the most: /api/ingest (writes) and /api/search (network fan-out).
"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi.responses import JSONResponse

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
RID_OK = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_STD = set(vars(logging.makeLogRecord({})))


class JsonFormatter(logging.Formatter):
    def format(self, r: logging.LogRecord) -> str:
        out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(r.created)) + f".{int(r.msecs):03d}Z",
               "level": r.levelname.lower(), "logger": r.name, "msg": r.getMessage(), "request_id": request_id.get()}
        out |= {k: v for k, v in vars(r).items() if k not in _STD and not k.startswith("_")}
        if r.exc_info:
            out["exc"] = self.formatException(r.exc_info)[-800:]
        return json.dumps(out, default=str)


def setup_logging(level: int = logging.INFO):
    root = logging.getLogger("internrank")
    if any(getattr(h, "_internrank", False) for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    h._internrank = True
    root.addHandler(h)
    root.setLevel(level)
    root.propagate = False


log = logging.getLogger("internrank.http")

# ---------------------------------------------------------------- per-route latency
_lat: dict[str, deque] = defaultdict(lambda: deque(maxlen=200))
_count: dict[str, int] = defaultdict(int)
_errors: dict[str, int] = defaultdict(int)
_lat_lock = threading.Lock()


def route_stats() -> dict:
    with _lat_lock:
        out = {}
        for k, d in _lat.items():
            s = sorted(d)
            out[k] = {"requests": _count[k], "errors": _errors[k], "p50_ms": round(s[len(s) // 2], 1),
                      "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))], 1)}
        return dict(sorted(out.items()))


def _route_key(scope) -> str:
    route = scope.get("route")
    method = scope["method"]
    if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
        method = "OTHER"
    return f"{method} {getattr(route, 'path', None) or 'unmatched'}"


class RequestContext:
    """Pure ASGI middleware: request id, timing, one log line per request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        hdr = dict(scope.get("headers") or [])
        incoming = hdr.get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if RID_OK.match(incoming) else uuid.uuid4().hex[:12]
        token = request_id.set(rid)
        t0, status = time.perf_counter(), {"code": 500}

        async def send_wrapped(msg):
            if msg["type"] == "http.response.start":
                status["code"] = msg["status"]
                msg["headers"] = list(msg.get("headers", [])) + [(b"x-request-id", rid.encode())]
            await send(msg)
        try:
            await self.app(scope, receive, send_wrapped)
        finally:
            ms = (time.perf_counter() - t0) * 1000
            key = _route_key(scope)
            if scope["path"] != "/metrics" and not scope["path"].startswith("/static/"):
                with _lat_lock:
                    _lat[key].append(ms)
                    _count[key] += 1
                    _errors[key] += status["code"] >= 500
            # path only: query strings can carry search text, and headers (tokens) are never logged
            log.info("request", extra={"method": scope["method"], "path": scope["path"], "route": key,
                                       "status": status["code"], "ms": round(ms, 1)})
            request_id.reset(token)


# ---------------------------------------------------------------- rate limits
class TokenBucket:
    def __init__(self, capacity: float, per_minute: float):
        self.capacity, self.rate = capacity, per_minute / 60.0
        self.state: dict[str, tuple[float, float]] = {}
        self.lock = threading.Lock()

    def take(self, who: str, now: float | None = None) -> float:
        """0 if allowed, else seconds until one token is available."""
        now = time.monotonic() if now is None else now
        with self.lock:
            tokens, last = self.state.get(who, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens >= 1:
                self.state[who] = (tokens - 1, now)
                return 0.0
            self.state[who] = (tokens, now)
            return (1 - tokens) / self.rate


LIMITS = {
    "ingest": TokenBucket(capacity=10, per_minute=30),
    "search": TokenBucket(capacity=10, per_minute=24),   # filter and sort changes re-run the search (cached: cheap)
    "preview": TokenBucket(capacity=20, per_minute=60),   # the filter sheet's live count: cached searches
    "sync": TokenBucket(capacity=20, per_minute=40),
    "login": TokenBucket(capacity=5, per_minute=2),
    "signup": TokenBucket(capacity=2, per_minute=0.5),
}


def limited(bucket: str, request) -> JSONResponse | None:
    who = request.client.host if request.client else "unknown"
    wait = LIMITS[bucket].take(who)
    if not wait:
        return None
    secs = max(1, round(wait))
    return JSONResponse({"error": "rate_limited", "detail": f"Too many {bucket} requests. Retry in {secs} s.",
                         "retry_after": secs}, status_code=429, headers={"Retry-After": str(secs)})
