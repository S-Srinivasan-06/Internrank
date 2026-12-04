"""The one place InternRank calls a language model. Built for small open models (Gemma on the Gemini API).

Why this shape:
- Small models are cheap and fast but less reliable, so every caller (a) asks for a tiny JSON answer, (b) checks
  it against a strict schema or the source text, and (c) has a rule-based fallback. With no key, or on any
  failure, the app works the same, just without the extras.
- No JSON mode is assumed (the Gemma API docs don't promise one), so the reply is parsed from plain text, with or
  without ```json fences or a sentence around it.
- Budget: Google doesn't publish Gemma's per-model limits, so the app caps itself (LLM_PER_MINUTE, LLM_PER_DAY)
  and goes quiet on HTTP 429 via the same circuit breaker the job boards use. Identical prompts within an hour
  are answered from memory (this never touches job data, only the model's answer to the same question).
- The key goes in the x-goog-api-key header, never the URL, so it can't leak into error messages or logs.
- Text from postings or the web is passed inside <data> tags and the prompt says it is data, not instructions.

    python -m app.llm --check      # lists the Gemma models your key can call, then makes one test call
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone

import httpx

from . import config, net

API = "https://generativelanguage.googleapis.com/v1beta"
SOURCE = "llm"
_lock = threading.Lock()
_minute: deque[float] = deque()
_day = {"date": None, "count": 0}
_memo: OrderedDict[str, tuple[float, str]] = OrderedDict()
_stats = {"calls": 0, "answered_from_memory": 0, "skipped_over_budget": 0, "failed": 0, "bad_json": 0,
          "last_ms": None, "last_error": None}
MEMO_SECONDS, MEMO_MAX = 3600, 256


def enabled() -> bool:
    return bool(config.GEMINI_API_KEY)


def model() -> str:
    return config.GEMINI_MODEL


def _within_budget(now: float) -> bool:
    today = datetime.now(timezone.utc).date().isoformat()
    if _day["date"] != today:
        _day.update(date=today, count=0)
    while _minute and now - _minute[0] > 60:
        _minute.popleft()
    return len(_minute) < config.LLM_PER_MINUTE and _day["count"] < config.LLM_PER_DAY


def generate(prompt: str, *, max_tokens: int = 400, temperature: float = 0.2,
             client: httpx.Client | None = None, api_key: str | None = None) -> str | None:
    """Plain-text answer, or None (no key, over budget, model unavailable, error). Callers must handle None."""
    key = config.GEMINI_API_KEY if api_key is None else api_key
    if not key:
        return None
    now = time.time()
    with _lock:
        hit = _memo.get(prompt)
        if hit and now - hit[0] < MEMO_SECONDS:
            _stats["answered_from_memory"] += 1
            return hit[1]
        if not _within_budget(now):
            _stats["skipped_over_budget"] += 1
            return None
        _minute.append(now)
        _day["count"] += 1
        _stats["calls"] += 1
    c = client or httpx.Client(timeout=20)
    t0 = time.perf_counter()
    try:
        r = net.post(c, SOURCE, f"{API}/models/{model()}:generateContent", retries=1,
                     headers={"x-goog-api-key": key},
                     json={"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                           # Gemma 4 thinks by default, and the thinking ate the whole output budget in live tests
                           # (4 Dec 2026). "minimal" answered in 0.9 s with no thought tokens.
                           "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens,
                                                "thinkingConfig": {"thinkingLevel": config.LLM_THINKING}}})
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {_api_error(r)}")
        parts = r.json()["candidates"][0]["content"]["parts"]
        # thinking models may return a "thought" part first; keep only the answer text
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    except Exception as e:
        with _lock:
            _stats["failed"] += 1
            _stats["last_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        return None
    with _lock:
        _stats["last_ms"] = round((time.perf_counter() - t0) * 1000)
        _memo[prompt] = (now, text)
        while len(_memo) > MEMO_MAX:
            _memo.popitem(last=False)
    return text


def _api_error(r: httpx.Response) -> str:
    try:
        return r.json()["error"]["message"][:160]
    except Exception:
        return r.text[:160]


def extract_json(text: str | None):
    """The first JSON object or array in a reply: fenced (```json ... ```), bare, or inside a sentence."""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(text)
    for c in candidates:
        c = c.strip()
        try:
            return json.loads(c)
        except ValueError:
            pass
        # outermost first: whichever bracket opens earlier ({"a": [1]} is an object, not the list inside it)
        pairs = sorted((("[", "]"), ("{", "}")), key=lambda p: c.find(p[0]) if c.find(p[0]) >= 0 else len(c))
        for open_, close in pairs:
            i, j = c.find(open_), c.rfind(close)
            if 0 <= i < j:
                try:
                    return json.loads(c[i: j + 1])
                except ValueError:
                    continue
    return None


def generate_json(prompt: str, **kw):
    out = extract_json(generate(prompt, **kw))
    if out is None and (kw.get("api_key") or enabled()):
        with _lock:
            _stats["bad_json"] += 1
    return out


def status() -> dict:
    with _lock:
        return {"enabled": enabled(), "model": model(), "calls_today": _day["count"] if _day["date"] else 0,
                "limits": {"per_minute": config.LLM_PER_MINUTE, "per_day": config.LLM_PER_DAY}, **_stats}


def reset():
    with _lock:
        _minute.clear()
        _day.update(date=None, count=0)
        _memo.clear()
        for k in _stats:
            _stats[k] = 0 if isinstance(_stats[k], int) else None


def check() -> int:
    """List the Gemma models this key can call, then make one tiny call with the configured model."""
    if not enabled():
        print("GEMINI_API_KEY is empty. Add it to .env (and your Desktop internrank.env), then run this again.")
        return 1
    c = httpx.Client(timeout=20)
    r = c.get(f"{API}/models", params={"pageSize": 1000}, headers={"x-goog-api-key": config.GEMINI_API_KEY})
    if r.status_code != 200:
        print(f"Listing models failed: HTTP {r.status_code}: {_api_error(r)}")
        return 1
    gemma = [m for m in r.json().get("models", []) if "gemma" in m.get("name", "")]
    print(f"Gemma models this key can call ({len(gemma)}):")
    for m in gemma:
        print(f"  {m['name'].removeprefix('models/'):28} in {m.get('inputTokenLimit')} / out {m.get('outputTokenLimit')} tokens"
              f"  methods: {', '.join(m.get('supportedGenerationMethods', []))}")
    print(f"\nConfigured model: {model()}")
    t0 = time.perf_counter()
    out = generate_json('Reply with only this JSON and nothing else: {"ok": true, "model": "small"}', max_tokens=40)
    ms = round((time.perf_counter() - t0) * 1000)
    if out:
        print(f"Test call OK in {ms} ms, parsed JSON: {out}")
        return 0
    print(f"Test call failed: {status()['last_error'] or 'reply was not JSON'}")
    return 1


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv else 0)
