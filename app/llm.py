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

import base64
import json
import os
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
_minute: dict[str, deque] = {}             # per model: each Gemma model has its own free quota
_day = {"date": None, "count": {}}
_memo: OrderedDict[str, tuple[float, str]] = OrderedDict()
_stats = {"calls": 0, "answered_from_memory": 0, "skipped_over_budget": 0, "failed": 0, "bad_json": 0, "unusable_search_reply": 0,
          "last_ms": None, "last_error": None}
MEMO_SECONDS, MEMO_MAX = 3600, 256


def enabled() -> bool:
    return bool(config.GEMINI_API_KEY)


def model() -> str:
    return config.GEMINI_MODEL


def _within_budget(now: float, name: str) -> bool:
    today = datetime.now(timezone.utc).date().isoformat()
    if _day["date"] != today:
        _day.update(date=today, count={})
    q = _minute.setdefault(name, deque())
    while q and now - q[0] > 60:
        q.popleft()
    per_minute, per_day = config.MODEL_CAPS.get(name, (config.LLM_PER_MINUTE, config.LLM_PER_DAY))
    return len(q) < min(per_minute, config.LLM_PER_MINUTE) and _day["count"].get(name, 0) < min(per_day, config.LLM_PER_DAY)


def models_to_try(model_name: str | None) -> list[str]:
    """The model asked for; with none named, the main Gemma model and then the backup one."""
    if model_name:
        return [model_name]
    return list(dict.fromkeys([model(), config.GEMINI_BACKUP_MODEL]))


def generate(prompt: str, *, max_tokens: int = 400, temperature: float = 0.2,
             client: httpx.Client | None = None, api_key: str | None = None,
             image: tuple[str, bytes] | None = None, model_name: str | None = None,
             timeout: float = 20, retries: int = 1) -> str | None:
    """Plain-text answer, or None (no key, over budget, model unavailable, error). Callers must handle None.
    With no model named, a busy or failing main model hands the same prompt to the backup model."""
    key = config.GEMINI_API_KEY if api_key is None else api_key
    if not key:
        return None
    with _lock:
        hit = _memo.get(prompt) if image is None and model_name is None else None
        if hit and time.time() - hit[0] < MEMO_SECONDS:
            _stats["answered_from_memory"] += 1
            return hit[1]
    for name in models_to_try(model_name):
        text = _generate_once(prompt, name, key, max_tokens, temperature, client, image, timeout, retries)
        if text is not None:
            if image is None and model_name is None:
                with _lock:
                    _memo[prompt] = (time.time(), text)
                    while len(_memo) > MEMO_MAX:
                        _memo.popitem(last=False)
            return text
    return None


def _generate_once(prompt, name, key, max_tokens, temperature, client, image, timeout, retries) -> str | None:
    now = time.time()
    with _lock:
        if not _within_budget(now, name):
            _stats["skipped_over_budget"] += 1
            return None
        _minute[name].append(now)
        _day["count"][name] = _day["count"].get(name, 0) + 1
        _stats["calls"] += 1
    parts = [{"text": prompt}]
    if image:
        mime, data = image
        parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode("ascii")}})
    generation = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if name.startswith("gemma-4"):
        generation["thinkingConfig"] = {"thinkingLevel": config.LLM_THINKING}
    c = client or httpx.Client(timeout=timeout)
    t0 = time.perf_counter()
    try:
        r = net.post(c, f"{SOURCE}:{name}", f"{API}/models/{name}:generateContent", retries=retries,  # breaker per model
                     headers={"x-goog-api-key": key},
                     json={"contents": [{"role": "user", "parts": parts}],
                           "generationConfig": generation})
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {_api_error(r)}")
        parts = r.json()["candidates"][0]["content"]["parts"]
        # thinking models may return a "thought" part first; keep only the answer text
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    except Exception as e:
        with _lock:
            _stats["failed"] += 1
            _stats["last_ms"] = round((time.perf_counter() - t0) * 1000)
            _stats["last_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        return None
    finally:
        if client is None:
            c.close()
    with _lock:
        _stats["last_ms"] = round((time.perf_counter() - t0) * 1000)
    return text


# gemini-embedding-001's free tier (1000 texts a day) ran out during the first backfill; embedding-2 has its own.
# Vectors from different models can't be compared, so the index re-embeds when this changes.
EMBED_MODEL = os.getenv("EMBED_MODEL", "").strip() or "gemini-embedding-2"
EMBED_DIMS = 256


def embed(texts: list[str], *, query: bool = False, client: httpx.Client | None = None,
          timeout: float = 20) -> list[list[float]] | None:
    """Embeddings for semantic search (batches of 100). None when there is no key or the call fails: callers then
    fall back to keyword (BM25) search only. Embedding calls don't count against the chat-model budget."""
    if not config.GEMINI_API_KEY or not texts:
        return None
    c = client or httpx.Client(timeout=timeout)
    task = "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
    out: list[list[float]] = []
    try:
        for i in range(0, len(texts), 100):
            chunk = texts[i:i + 100]
            r = net.post(c, "embeddings", f"{API}/models/{EMBED_MODEL}:batchEmbedContents", retries=1,
                         headers={"x-goog-api-key": config.GEMINI_API_KEY},
                         json={"requests": [{"model": f"models/{EMBED_MODEL}", "taskType": task,
                                             "outputDimensionality": EMBED_DIMS,
                                             "content": {"parts": [{"text": t[:1200]}]}} for t in chunk]})
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}: {_api_error(r)}")
            out += [e["values"] for e in r.json()["embeddings"]]
    except Exception as e:
        with _lock:
            _stats["last_error"] = f"embed {type(e).__name__}: {str(e)[:160]}"
        return None
    return out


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
    text = generate(prompt, **kw)
    if text is None:
        return None
    out = extract_json(text)
    if out is None:
        with _lock:
            _stats["bad_json"] += 1
    return out


def record_unusable_search_reply():
    with _lock:
        _stats["unusable_search_reply"] += 1


def status() -> dict:
    with _lock:
        return {"enabled": enabled(), "model": model(), "backup_model": config.GEMINI_BACKUP_MODEL,
                "calls_today": sum(_day["count"].values()) if _day["date"] else 0,
                "calls_today_by_model": dict(_day["count"]) if _day["date"] else {},
                "limits": {"per_minute": config.LLM_PER_MINUTE, "per_day": config.LLM_PER_DAY}, **_stats}


def reset():
    with _lock:
        _minute.clear()
        _day.update(date=None, count={})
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
