"""InternRank: local-only internship search and ranking. Run: uvicorn app.main:app --reload"""
import asyncio
import hmac
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import json

from . import config, engine, expand, ingest, rules, scheduler
from .providers import get_provider as _get_provider, live_config
from .sources import ATS
from .store import Store

STATIC = Path(__file__).resolve().parent.parent / "static"
store = Store(config.DB_PATH)


def get_provider():
    return _get_provider(store)


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(scheduler.loop(store, get_provider))
    yield
    task.cancel()


app = FastAPI(title="InternRank", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    keywords: list[str] | None = None   # edited keywords from the UI; skips expansion
    filters: dict = {}
    use_llm: bool = True


class SavedIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    query: str
    keywords: list[str]
    filters: dict = {}
    schedule_time: str = config.SCHEDULE_TIME


class Board(BaseModel):
    ats: str
    slug: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9._-]+$")
    company: str = ""


class SettingsIn(BaseModel):
    demo_mode: bool | None = None
    boards: list[Board] | None = None
    brave_key: str | None = None      # write-only: never returned by the API


class OverrideIn(BaseModel):
    rule: str
    value: dict | None = None     # None clears your answer
    note: str = Field("", max_length=300)


class SavedPatch(BaseModel):
    enabled: bool | None = None
    schedule_time: str | None = None
    keywords: list[str] | None = None


def card(it: dict) -> dict:
    f = it["facts"]
    return {k: it.get(k) for k in ("id", "title", "company", "url", "source", "source_host", "source_type",
                                   "status", "pay_monthly_inr", "deadline", "location_summary", "is_demo",
                                   "matched_keywords", "snippet")} | {
        "pay_status": f["pay"]["status"], "role_type": f["role_type"], "work_mode": f["location"]["mode"],
        "reasons": [c for c in it["eval"]["checks"] if c["result"] != "pass"]}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/healthz")
def healthz():
    """Liveness for monitors: touches only the local database, never providers or keys."""
    if store.ping():
        return {"status": "ok", "database": "ok"}
    return JSONResponse({"status": "error", "database": "unavailable"}, status_code=503)


def _ingest_error(status: int, error: str, detail: str) -> JSONResponse:
    return JSONResponse({"error": error, "detail": detail}, status_code=status)


@app.get("/api/ingest/schema")
def ingest_schema():
    return ingest.json_schema()


@app.post("/api/ingest")
async def ingest_postings(request: Request):
    """Agent-facing: check the token before reading the body, cap the body while reading it, then validate."""
    if not config.INGEST_TOKEN:
        return _ingest_error(503, "ingest_disabled", "Ingest is off on this machine: the owner has not set INGEST_TOKEN.")
    sent = request.headers.get("x-ingest-token", "")
    if not hmac.compare_digest(sent.encode(), config.INGEST_TOKEN.encode()):
        return _ingest_error(401, "unauthorized", "Send the shared secret in the X-Ingest-Token header.")
    too_big = _ingest_error(413, "body_too_large", f"Send at most {ingest.MAX_BODY_BYTES} bytes per request "
                            f"and {ingest.MAX_POSTINGS} postings; split the batch and reuse the same run_id.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > ingest.MAX_BODY_BYTES:
        return too_big
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > ingest.MAX_BODY_BYTES:
            return too_big
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as e:
        return JSONResponse({"accepted": 0, "duplicates": 0, "new_matches": [], "rejected_items": [ingest.err(
            None, "body", f"not valid JSON ({str(e)[:120]})", "a UTF-8 JSON object", ingest.example_body())]},
            status_code=422)
    code, out = await run_in_threadpool(ingest.ingest, store, payload)
    return JSONResponse(out, status_code=code)


@app.get("/api/status")
def status():
    c = live_config(store)
    return {"demo_mode": c["demo"], "boards": c["boards"], "brave": bool(config.BRAVE_API_KEY), "llm": bool(config.GEMINI_API_KEY),
            "schedule_time": config.SCHEDULE_TIME, "fx_note": config.FX_NOTE,
            "floors": {"engineering": config.FLOOR_ENGINEERING, "research": config.FLOOR_RESEARCH}}


@app.put("/api/settings")
def put_settings(body: SettingsIn):
    if body.demo_mode is not None:
        store.set_setting("demo_mode", body.demo_mode)
    if body.boards is not None:
        bad = [b.ats for b in body.boards if b.ats not in ATS]
        if bad:
            raise HTTPException(422, f"Unknown job board type: {bad[0]}")
        store.set_setting("boards", [b.model_dump() | {"slug": b.slug.lower()} for b in body.boards])
    if body.brave_key is not None:
        config.save_brave_key(body.brave_key)
    return status()


@app.post("/api/expand")
def do_expand(body: SearchIn):
    return expand.expand(body.query, body.use_llm)


@app.post("/api/search")
def do_search(body: SearchIn):
    exp = {"keywords": body.keywords, "source": "edited"} if body.keywords else expand.expand(body.query, body.use_llm)
    try:
        res = engine.search(store, get_provider(), exp["keywords"], body.filters)
    except Exception as e:
        raise HTTPException(502, f"Search provider error: {e}")
    return {"keywords": exp["keywords"], "expansion_source": exp["source"], "demo_mode": live_config(store)["demo"],
            "warnings": res.get("warnings", []),
            "match": [card(i) for i in res["match"]],
            "needs_verification": [card(i) for i in res["needs_verification"]],
            "rejected": [card(i) for i in res["rejected"]]}


@app.get("/api/listing/{lid}")
def listing(lid: int):
    it = store.listing(lid)
    if not it:
        raise HTTPException(404, "Not found")
    ov = store.overrides(it["canonical_url"])
    return it | {"overrides": ov, "facts": rules.apply_overrides(it["facts"], ov)}


@app.put("/api/listing/{lid}/override")
def set_override(lid: int, body: OverrideIn):
    """Settle a check yourself. Changing a check the rules had already decided also files a
    misread report (GET /api/flags) so the patterns can be fixed later."""
    it = store.listing(lid)
    if not it:
        raise HTTPException(404, "Not found")
    if body.rule not in rules.FACT_RULES | rules.RESULT_RULES:
        raise HTTPException(422, f"Unknown rule: {body.rule}")
    shown = next((c for c in it["eval"]["checks"] if c["rule"] == body.rule), None)
    if body.value is not None and shown and shown["result"] in ("pass", "fail") and not shown.get("by_user"):
        store.add_flag(canonical_url=it["canonical_url"], url=it["url"], title=it["title"], rule=body.rule,
                       shown_result=shown["result"], shown_detail=shown["detail"], evidence=shown.get("evidence"),
                       note=body.note or json.dumps(body.value))
    store.set_override(it["canonical_url"], body.rule, body.value)
    ov = store.overrides(it["canonical_url"])
    ev = rules.evaluate(it["facts"], ov)
    eff = rules.apply_overrides(it["facts"], ov)
    store.update_eval(lid, ev, eff["pay"].get("monthly_inr"), engine.location_summary(eff))
    return listing(lid)


@app.get("/api/flags")
def flags():
    """Every check you corrected, with what the rules had said and the evidence they used."""
    return store.flags()


@app.get("/api/saved")
def list_saved():
    return [s | {"runs": store.runs(s["id"], 5)} for s in store.saved()]


@app.post("/api/saved")
def add_saved(body: SavedIn):
    sid = store.add_saved(body.name, body.query, body.keywords, body.filters, body.schedule_time)
    return store.saved(sid)


@app.patch("/api/saved/{sid}")
def patch_saved(sid: int, body: SavedPatch):
    if not store.saved(sid):
        raise HTTPException(404, "Not found")
    upd = {k: (int(v) if isinstance(v, bool) else v) for k, v in body.model_dump().items() if v is not None}
    store.update_saved(sid, **upd)
    return store.saved(sid)


@app.delete("/api/saved/{sid}")
def delete_saved(sid: int):
    store.delete_saved(sid)
    return {"ok": True}


@app.post("/api/saved/{sid}/run")
def run_now(sid: int):
    if not store.saved(sid):
        raise HTTPException(404, "Not found")
    return engine.run_saved(store, get_provider(), sid, "manual")
