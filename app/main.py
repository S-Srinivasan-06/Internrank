"""InternRank: local-only internship search and ranking. Run: uvicorn app.main:app --reload"""
import asyncio
import os
import threading
import hashlib
import hmac
import json
import re
import sqlite3
from tempfile import NamedTemporaryFile
from threading import Lock
from time import perf_counter
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import resume_ai, skills_edit, accounts, analytics, assistant, describe, fields as fieldmap, jobindex, legacy, company, config, engine, llm, expand, filters, ingest, metrics, net, observe, resume, rules, scheduler, semantic, tracker
from .assets import IMMUTABLE, STATIC, assets
from .jobs import jobs
from .providers import get_provider as _get_provider, live_config
from .sources import ATS, LiveProvider
from .store import Store, now_iso
from .reference_jobs import POSTINGS

observe.setup_logging()
store = Store(config.DB_PATH)


def get_provider():
    return _get_provider(store)


@asynccontextmanager
async def lifespan(app):
    if config.HOSTED:
        yield
        return
    jobs.start()
    if store.get_setting("filters") is None:      # first start since rules became filters: re-check stored listings
        store.set_setting("filters", filters.DEFAULTS)
        jobs.submit("recheck", "recheck-all", engine.reevaluate_all, store)
    task = asyncio.create_task(scheduler.loop(store, get_provider))
    stop = threading.Event()
    if os.getenv("INDEX_REFRESH", "1") == "1":
        threading.Thread(target=jobindex.keep_fresh, args=(stop,), name="index-refresh", daemon=True).start()
    yield
    stop.set()
    task.cancel()


app = FastAPI(
    title="InternRank",
    lifespan=lifespan,
    openapi_url=None if config.HOSTED else "/openapi.json",
    # Vercel instruments the ASGI runtime. Its OpenTelemetry log API can differ from FastAPI's.
    telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False} if config.HOSTED else None,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)      # JSON lists and the JS/CSS compress 4-6x
app.add_middleware(observe.RequestContext)                 # outermost: request id + timing cover everything


HOSTED_ROUTES = {("GET", "/healthz"), ("GET", "/api/status"), ("GET", "/api/filters"),
                 ("GET", "/api/admin/analytics"), ("GET", "/api/query-catalog"), ("GET", "/api/locations"), ("GET", "/api/sources/health"),
                 ("POST", "/api/search"), ("POST", "/api/chat"), ("POST", "/api/assistant"),
                 ("POST", "/api/cron/refresh"), ("POST", "/api/cron/embed")}
HOSTED_PREFIXES = ("/api/job/",)


ACCOUNT_ROUTES = {("POST", "/api/account/login"), ("POST", "/api/account/signup"), ("GET", "/api/resume"),
                  ("POST", "/api/resume/skills"), ("GET", "/api/resume/suggestions"),
                  ("PUT", "/api/account/applications"),
                  ("POST", "/api/resume"), ("DELETE", "/api/resume")}


@app.middleware("http")
async def hosted_search_only(request: Request, call_next):
    path = request.url.path
    if config.HOSTED and (path == "/healthz" or path.startswith(("/api/", "/docs", "/redoc", "/openapi.json"))):
        account_route = config.ACCOUNTS and (request.method, path) in ACCOUNT_ROUTES
        if ((request.method, path) not in HOSTED_ROUTES and not account_route
                and not (request.method == "GET" and path.startswith(HOSTED_PREFIXES))):
            return JSONResponse({"detail": "Use the local app for this feature."}, status_code=404)
        if account_route:
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
    return await call_next(request)


def etag_json(request: Request, payload) -> Response:
    """JSON with a weak ETag; a repeat poll with If-None-Match gets an empty 304."""
    body = json.dumps(payload, separators=(",", ":"), default=str).encode()
    tag = 'W/"' + hashlib.sha1(body).hexdigest()[:20] + '"'
    headers = {"ETag": tag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@app.get("/metrics")
def scrape_metrics(request: Request):
    if not config.METRICS_TOKEN:
        raise HTTPException(404)
    sent = request.headers.get("authorization", "")
    if not hmac.compare_digest(sent.encode(), ("Bearer " + config.METRICS_TOKEN).encode()):
        raise HTTPException(401, "Metrics credentials required.", headers={"WWW-Authenticate": "Bearer"})
    return Response(metrics.exposition(), media_type="text/plain; version=0.0.4",
                    headers={"Cache-Control": "no-store"})


@app.get("/admin")
def admin_console():
    if not analytics.enabled():
        raise HTTPException(404, "Admin analytics is disabled.")
    assets.refresh()
    html = assets._rewrite((STATIC / "admin.html").read_text(encoding="utf-8"), assets.url_of)
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/api/admin/analytics")
def admin_analytics(request: Request, days: int = Query(7, ge=1, le=30)):
    analytics.require_admin(request.headers.get("authorization"))
    return JSONResponse({"days": days, "daily": analytics.daily(days),
                         "live_sources": net.all_stats()}, headers={"Cache-Control": "no-store"})


@app.get("/static/{path:path}")
def static_file(path: str):
    hit = assets.lookup("/static/" + path)
    if hit:
        data, ctype = hit
        return Response(data, media_type=ctype, headers={"Cache-Control": IMMUTABLE})
    f = (STATIC / path).resolve()
    if STATIC in f.parents and f.is_file():      # an unhashed name (old link, dev): serve it, but revalidate
        return Response(f.read_bytes(), media_type=None, headers={"Cache-Control": "no-cache"})
    raise HTTPException(404, "Not found")


class SearchIn(BaseModel):
    query: str = Field("", max_length=200)
    keywords: list[str] | None = Field(None, max_length=30)  # edited terms skip expansion
    filters: dict = {}
    use_llm: bool = True
    ignore_intent: bool = False
    reference_only: bool = False
    page: int = Field(1, ge=1)
    snapshot: bool = False
    preview: bool = False          # only counting what a draft of filters would show
    title_only: bool = False       # the search words must be in the job title


class ApplicationItem(BaseModel):
    id: int
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=200)
    url: str | None = Field(None, max_length=2000)
    status: Literal["Saved", "Applied", "OA/Assessment", "Interview", "Offer", "Rejected", "Ghosted", "Withdrawn"] = "Applied"
    applied_on: str | None = Field(None, max_length=10)
    next_step: str | None = Field(None, max_length=200)
    next_date: str | None = Field(None, max_length=10)
    history: list[dict[str, Annotated[str, Field(max_length=20)]]] = Field(default_factory=list, max_length=50)
    updated: int = 0
    deleted: bool = False


class ApplicationSync(BaseModel):
    items: list[ApplicationItem] = Field(default_factory=list, max_length=500)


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


Status = Literal["Saved", "Applied", "OA/Assessment", "Interview", "Offer", "Rejected", "Ghosted", "Withdrawn"]
assert list(Status.__args__) == tracker.STATUSES


class ApplicationPatch(BaseModel):
    company: str | None = Field(None, min_length=1, max_length=120)
    role: str | None = Field(None, min_length=1, max_length=200)
    url: str | None = Field(None, max_length=2000, pattern=r"^https?://")
    applied_on: date | None = None
    status: Status | None = None
    next_step: str | None = Field(None, max_length=200)
    next_date: date | None = None
    contact_channel: str | None = Field(None, max_length=120)
    notes: str | None = Field(None, max_length=2000)


class ApplicationIn(ApplicationPatch):
    listing_id: int | None = None       # "Mark applied" on a listing: company, role and URL are prefilled from it
    status: Status = "Applied"


class FiltersIn(BaseModel):
    """Every field optional: only what you send changes. preset replaces everything first."""
    preset: Literal["none"] | None = None
    paid_only: bool | None = None
    off_campus: bool | None = None
    min_stipend_engineering: int | None = Field(None, ge=0, le=10_000_000)
    min_stipend_research: int | None = Field(None, ge=0, le=10_000_000)
    pay_stated_only: bool | None = None
    remote_india: bool | None = None
    summer_year: int | None = Field(None, ge=0, le=2100)
    visa_if_overseas: bool | None = None
    open_only: bool | None = None
    my_batch: bool | None = None
    strict: bool | None = None
    countries: list[Annotated[str, Field(max_length=3)]] | None = Field(None, max_length=60)
    places: list[Annotated[str, Field(max_length=60)]] | None = Field(None, max_length=60)
    opens_within_days: int | None = Field(None, ge=0, le=730)
    work_mode: Literal["any", "remote", "onsite", "hybrid", "in_person"] | list[Literal["remote", "onsite", "hybrid", "in_person"]] | None = None
    role_type: Literal["any", "engineering", "research"] | list[Literal["engineering", "research"]] | None = None
    fields: list[Literal[fieldmap.IDS]] | None = Field(None, max_length=25)
    country: Literal["any", "india", "outside_india"] | None = None
    source_types: list[Literal["direct", "ats", "university", "aggregator"]] | None = None
    deadline_within_days: int | None = Field(None, ge=0, le=730)
    hide_no_deadline: bool | None = None
    posted_within_days: int | None = Field(None, ge=0, le=730)
    companies_include: str | None = Field(None, max_length=500)
    companies_exclude: str | None = Field(None, max_length=500)
    schedule: Literal["any", "full_time", "part_time"] | None = None
    duration_months: int | None = Field(None, ge=0, le=24)
    opening: Literal["any", "opened", "upcoming"] | None = None
    title_any: str | None = Field(None, max_length=500)
    exclude_words: str | None = Field(None, max_length=500)
    min_fit: int | None = Field(None, ge=0, le=100)
    hide_applied: bool | None = None
    hide_removed: bool | None = None
    sort: Literal["relevance", "stipend", "deadline", "newest", "duration", "opening", "fit"] | None = None


def card(it: dict) -> dict:
    f = it["facts"]
    return {k: it.get(k) for k in ("id", "title", "company", "url", "source", "source_host", "source_type",
                                   "status", "pay_monthly_inr", "deadline", "location_summary", "is_demo",
                                   "matched_keywords", "snippet")} | {
        "pay_text": jobindex.pay_text(f["pay"]), "pay_status": f["pay"]["status"], "role_type": f["role_type"], "work_mode": f["location"]["mode"],
        "fit": it.get("fit"), "gone_at": it.get("gone_at"),
        "published_at": f.get("published_at"), "opens_at": f.get("opens_at"),
        "countries": filters.countries_of(f), "places": f["location"].get("places") or [], "fields": fieldmap.of_item(it),
        "reference_lead": f.get("reference_lead", False), "duration_months": (f.get("duration") or {}).get("months"),
        **describe.describe(it.get("title") or "", it.get("text") or it.get("snippet") or "", it.get("company") or ""),
        "reasons": [c for c in it["eval"]["checks"] if c["result"] != "pass" and c.get("active", True)]}


@app.get("/api/locations")
def locations():
    """Every country and city in the job list with its posting count, so the filter can offer them before a search."""
    jobindex.INDEX.ensure()
    out = filters.facets([(c, False) for c in jobindex.INDEX.cards], {}, engine.today_ist())
    return JSONResponse({"countries": out["countries"], "places": out["places"], "fields": out["fields"]},
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/api/filters")
def get_filters():
    p = engine.prefs_of(store)
    return {"filters": p, "active": filters.active_count(p), "defaults": filters.DEFAULTS,
            "resume": bool(store.get_setting("resume"))}


@app.put("/api/filters")
async def put_filters(body: FiltersIn):
    """Save your filters and re-check every stored listing against them."""
    sent = body.model_dump(exclude_unset=True)
    preset = sent.pop("preset", None)
    base = filters.DEFAULTS if preset == "none" else engine.prefs_of(store)
    new = filters.merge(base | {k: v for k, v in sent.items() if v is not None})
    store.set_setting("filters", new)
    n = await run_in_threadpool(engine.reevaluate_all, store)
    return get_filters() | {"listings_rechecked": n}


@app.get("/")
def index(request: Request):
    assets.refresh()
    headers = {"ETag": assets.index_etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == assets.index_etag:
        return Response(status_code=304, headers=headers)
    return Response(assets.index, media_type="text/html; charset=utf-8", headers=headers)


@app.get("/api/changes")
def changes(request: Request, since: str | None = None):
    """The UI polls this every 30 s: three indexed COUNT queries, usually answered 304."""
    now = now_iso()
    if not since:
        return {"cursor": now, "new_listings": 0, "applications_changed": 0, "ingest_runs": 0}
    try:
        datetime.fromisoformat(since)
    except ValueError:
        raise HTTPException(422, "since must be the cursor from the previous call (ISO 8601).")
    counts = store.changes_since(since)
    # the cursor only moves when something changed, so an idle poll is byte-identical and gets a 304
    return etag_json(request, {"cursor": now if any(counts.values()) else since} | counts)


@app.get("/api/sources/health")
def sources_health():
    """Per-source success, latency and breaker state; per-route latency; background job counts."""
    by_status: dict[str, int] = {}
    for j in list(jobs.jobs.values()):
        by_status[j.status] = by_status.get(j.status, 0) + 1
    sources, model = net.all_stats(), llm.status()
    if config.HOSTED:                      # public site: counts only, no error text
        sources = {k: v | {"last_error": None} for k, v in sources.items()}
        model = model | {"last_error": None}
    return {"sources": sources, "routes": observe.route_stats(), "jobs": by_status, "llm": model}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: int):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "No such job (finished jobs are kept for an hour).")
    return j.public()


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
    """Agent-facing: rate limit, check the token before reading the body, cap the body while reading it, validate."""
    if limit := observe.limited("ingest", request):    # before the token check, so guessing the token is slow too
        return limit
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
        return JSONResponse(ingest.empty_result(rejected_items=[ingest.err(
            None, "body", f"not valid JSON ({str(e)[:120]})", "a UTF-8 JSON object", ingest.example_body())]),
            status_code=422)
    code, out = await run_in_threadpool(ingest.ingest, store, payload)
    return JSONResponse(out, status_code=code)


@app.get("/api/listings")
def list_listings(request: Request, source: Literal["any", "agent"] = "any",
                  status: Literal["match", "needs_verification", "rejected"] | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    """Stored listings without running a search: the Inbox, where postings sent by agents show up.
    Your plain filters apply here too (work mode, companies, words...); rule filters are in each status."""
    rows, _ = store.listings_page("agent:" if source == "agent" else None, status, 100_000, 0)
    prefs = engine.prefs_of(store)
    kept, fits, _ = engine.filter_items(store, rows, prefs)
    key = filters.sort_key(prefs["sort"] if prefs["sort"] != "relevance" else "newest", fits)
    kept.sort(key=key)
    total, items = len(kept), kept[offset: offset + limit]
    out = []
    for it in items:
        c = card(it | {"fit": fits.get(it["id"])}) | {"first_seen": it["first_seen"]}
        a = store.application_for_listing(it["id"])
        out.append(c | {"application_status": a["status"] if a else None})
    return etag_json(request, {"items": out, "total": total, "limit": limit, "offset": offset})


# --- résumé (stored on this computer only)
MAX_RESUME_BYTES = 5_000_000
_resume_lock = Lock()


def _resume_summary(r: dict | None) -> dict:
    if not r:
        return {"uploaded": False}
    return {"uploaded": True, "filename": r["filename"], "extractor": r["extractor"], "uploaded_at": r.get("uploaded_at"),
            "split_words_fixed": r["split_words_fixed"], "sections": list(dict.fromkeys([k for k, v in r["sections"].items() if v] + (r.get("model_sections") or []))),
            "contact": r["contact"], "education": r["education"], "skills": r["skills"], "all_skills": r["all_skills"],
            "added_skills": r.get("added_skills") or [], "read_by": r.get("read_by"), "reader_note": r.get("reader_note"),
            "suggested_keywords": r["suggested_keywords"]}


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


@app.post("/api/account/login")
def account_login(body: LoginIn, request: Request):
    if not config.ACCOUNTS:
        raise HTTPException(404)
    if limit := observe.limited("login", request):
        return limit
    email = body.email.strip()
    if email.lower() == "admin" and config.ADMIN_LOGIN_EMAIL:
        email = config.ADMIN_LOGIN_EMAIL
    return accounts.login(email, body.password)


@app.post("/api/account/signup", status_code=202)
def account_signup(body: LoginIn, request: Request):
    if not config.ACCOUNTS:
        raise HTTPException(404)
    if limit := observe.limited("signup", request):
        return limit
    email = body.email.strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(body.password) < 8:
        raise HTTPException(422, "Use a valid email and a password with at least 8 characters.")
    return accounts.signup(email, body.password)


@app.put("/api/account/applications")
def sync_applications(body: ApplicationSync, request: Request):
    """Merge this device's tracker with the signed-in user's and return the result."""
    if limit := observe.limited("sync", request):
        return limit
    if not config.ACCOUNTS:
        raise HTTPException(404, "Accounts are not set up.")
    account = accounts.AccountApplications(request.headers.get("authorization"))
    return {"items": account.sync([i.model_dump() for i in body.items])}


@app.get("/api/resume")
def get_resume(request: Request):
    if config.ACCOUNTS:
        row = accounts.AccountResume(request.headers.get("authorization")).read()
        return _resume_summary(row["profile"] if row else None)
    return _resume_summary(store.get_setting("resume"))


@app.post("/api/resume")
async def upload_resume(request: Request):
    """Body: the raw file bytes (PDF, DOCX, PNG or JPEG). Header X-Filename: its name. Header X-Allow-Vision: 1 lets
    Gemini read it (the file is sent to Google); without it only the built-in parser runs."""
    name = Path(unquote(request.headers.get("x-filename", "resume.pdf")).replace("\\", "/")).name[:120]
    if "\x00" in name or ":" in name:
        raise HTTPException(422, "Use a filename without special path characters.")
    image = name.lower().endswith((".png", ".jpg", ".jpeg"))
    if not image and not name.lower().endswith((".pdf", ".docx")):
        raise HTTPException(422, "Upload a PDF, DOCX, PNG or JPEG.")
    allowed = request.headers.get("x-allow-vision") == "1"
    if image and not allowed:
        raise HTTPException(422, "Confirm image transcription before sending a photo to the configured model.")
    account = None
    previous = None
    if config.ACCOUNTS:
        account = await run_in_threadpool(accounts.AccountResume, request.headers.get("authorization"))
        previous = await run_in_threadpool(account.read)
    limit = 4_000_000 if config.HOSTED else MAX_RESUME_BYTES
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, f"The file is larger than {limit // 1_000_000} MB.")
        data += chunk
    try:
        parsed = await run_in_threadpool(resume_ai.parse, bytes(data), name, allowed)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    old = (previous or {}).get("profile") if account else store.get_setting("resume")
    profile = skills_edit.carry_over(parsed, old) | {"uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if account:
        await run_in_threadpool(account.replace, profile, previous)
        return _resume_summary(profile) | {"listings_rechecked": 0}
    with _resume_lock:
        config.RESUME_DIR.mkdir(parents=True, exist_ok=True)
        destination = config.RESUME_DIR / name
        with NamedTemporaryFile(dir=config.RESUME_DIR, delete=False) as temporary:
            staged = Path(temporary.name)
            temporary.write(data)
        try:
            staged.replace(destination)
            store.set_setting("resume", profile)
            for old in config.RESUME_DIR.glob("*"):
                if old.is_file() and old != destination:
                    old.unlink()
        finally:
            staged.unlink(missing_ok=True)
    n = await run_in_threadpool(engine.reevaluate_all, store)   # the Eligible batch check depends on the résumé
    return _resume_summary(profile) | {"listings_rechecked": n}


class SkillEdit(BaseModel):
    add: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default_factory=list, max_length=30)
    remove: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default_factory=list, max_length=30)


def _stored_resume(request: Request):
    if config.ACCOUNTS:
        account = accounts.AccountResume(request.headers.get("authorization"))
        row = account.read()
        return account, row, row["profile"] if row else None
    return None, None, store.get_setting("resume")


@app.post("/api/resume/skills")
def edit_skills(body: SkillEdit, request: Request):
    """Add or remove skills on your InternRank profile (your file is not changed)."""
    if limit := observe.limited("sync", request):
        return limit
    with _resume_lock:
        account, row, profile = _stored_resume(request)
        if not profile:
            raise HTTPException(404, "Upload a résumé first.")
        profile = skills_edit.apply(profile, body.add, body.remove)
        if account:
            account.replace(profile, row)
        else:
            store.set_setting("resume", profile)
    return _resume_summary(profile)


@app.get("/api/resume/suggestions")
def skill_suggestions(request: Request):
    """Skills the current postings ask for alongside yours, and the names the box can complete."""
    _, _, profile = _stored_resume(request)
    if not profile:
        raise HTTPException(404, "Upload a résumé first.")
    return skills_edit.suggestions(profile)


@app.delete("/api/resume")
def delete_resume(request: Request):
    if config.ACCOUNTS:
        accounts.AccountResume(request.headers.get("authorization")).delete()
        return {"uploaded": False, "listings_rechecked": 0}
    with _resume_lock:
        store.set_setting("resume", None)
        if config.RESUME_DIR.exists():
            for f in config.RESUME_DIR.glob("*"):
                if f.is_file():
                    f.unlink()
    return {"uploaded": False, "listings_rechecked": engine.reevaluate_all(store)}


COMPANY_TTL_DAYS = 7


@app.get("/api/listing/{lid}/company")
def listing_company(lid: int, refresh: bool = False):
    """Company checks for a listing: cached per company for a week, otherwise run as a background job.
    Answers {"status": "done", "data": ...} or {"status": "queued", "job_id": ...} to poll at /api/jobs/{id}."""
    it = store.listing(lid)
    if not it:
        raise HTTPException(404, "Not found")
    key = (company.board_of(it) or {}).get("slug") or company.company_domain(it) or (it["company"] or "").lower()
    key = f"{key}|{(it['company'] or '').lower()}"
    cached = store.company(key)
    if cached and not refresh:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(cached["fetched_at"])
        if age.days < COMPANY_TTL_DAYS:
            return {"status": "done", "data": cached}

    def run(listing=it, key=key):
        data = company.profile(listing)
        store.set_company(key, listing["company"], data)
        return store.company(key)
    job = jobs.submit("company", key, run)
    return {"status": job.status, "job_id": job.id}


@app.get("/api/listing/{lid}/fit")
def listing_fit(lid: int):
    """Skills fit and ATS check for one listing against your résumé. Never changes the rule status."""
    it = store.listing(lid)
    if not it:
        raise HTTPException(404, "Not found")
    r = store.get_setting("resume")
    if not r:
        return {"resume": False}
    posting = f"{it['title']}\n{it['text']}"
    return {"resume": True, "fit": resume.fit(r, posting), "ats": resume.ats_check(r, posting)}


# --- application tracker
def _db_date(v):
    return v.isoformat() if isinstance(v, date) else v


def _export() -> dict:
    return tracker.export_xlsx([tracker.with_flags(a) for a in store.applications()], config.TRACKER_PATH)


@app.get("/api/applications")
def list_applications(request: Request):
    out = []
    for a in store.applications():
        it = store.listing(a["listing_id"]) if a["listing_id"] else None
        out.append(tracker.with_flags(a) | {"listing_gone": bool(it and it.get("gone_at"))})
    return etag_json(request, out)


@app.post("/api/applications")
def add_application(body: ApplicationIn):
    d = {k: _db_date(v) for k, v in body.model_dump(exclude_unset=True).items()}
    d.setdefault("status", "Applied")
    if body.listing_id is not None:
        it = store.listing(body.listing_id)
        if not it:
            raise HTTPException(404, "No such listing.")
        existing = store.application_for_listing(body.listing_id)
        if existing:   # "Mark applied" twice is not an error: return the one already tracked
            return {"application": tracker.with_flags(existing), "existing": True, "export": None}
        d.setdefault("company", it["company"])
        d.setdefault("role", it["title"])
        d.setdefault("url", it["url"])
    if not d.get("company") or not d.get("role"):
        raise HTTPException(422, "company and role are required when there is no listing_id.")
    if d["status"] != "Saved":
        d.setdefault("applied_on", engine.today_ist().isoformat())
    try:
        aid = store.add_application(d)
    except sqlite3.IntegrityError:   # two "Mark applied" at once (two tabs): the unique index lets one win
        existing = store.application_for_listing(body.listing_id)
        return {"application": tracker.with_flags(existing), "existing": True, "export": None}
    return {"application": tracker.with_flags(store.application(aid)), "existing": False, "export": _export()}


@app.patch("/api/applications/{aid}")
def patch_application(aid: int, body: ApplicationPatch):
    d = {k: _db_date(v) for k, v in body.model_dump(exclude_unset=True).items()}
    for k in ("company", "role", "status"):
        if k in d and d[k] is None:
            raise HTTPException(422, f"{k} can't be empty.")
    if not store.application(aid):
        raise HTTPException(404, "No such application.")
    store.update_application(aid, d)
    return {"application": tracker.with_flags(store.application(aid)), "export": _export()}


@app.delete("/api/applications/{aid}")
def delete_application(aid: int):
    if not store.delete_application(aid):
        raise HTTPException(404, "No such application.")
    return {"ok": True, "export": _export()}


@app.post("/api/applications/export")
def export_applications():
    return _export()


@app.get("/api/status")
def status():
    from .discovery import FREE_SOURCES

    c = live_config(store)
    return {"hosted": config.HOSTED, "accounts": config.ACCOUNTS, "admin_enabled": analytics.enabled(),
            "resume_vision": bool(config.RESUME_VISION_MODEL and llm.enabled()), "free_sources": list(FREE_SOURCES), "searxng": bool(config.SEARXNG_URL), "demo_mode": c["demo"], "boards": c["boards"], "brave": bool(config.BRAVE_API_KEY), "llm": bool(config.GEMINI_API_KEY), "llm_model": llm.model(),
            "schedule_time": config.SCHEDULE_TIME, "fx_note": config.FX_NOTE, "reference_count": len(POSTINGS)}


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


@app.get("/api/query-catalog")
def query_catalog():
    from .query_catalog import QUERIES
    return {"queries": QUERIES}


@app.post("/api/expand")
def do_expand(body: SearchIn, request: Request):
    if config.HOSTED and body.use_llm:
        try:
            accounts.identity(request.headers.get("authorization"))
        except HTTPException:
            body.use_llm = False
    return expand.expand(body.query, body.use_llm)


def _profile(request: Request):
    """The signed-in user's parsed résumé, if any. A missing or expired sign-in never fails a search."""
    if not (config.ACCOUNTS and request.headers.get("authorization")):
        return store.get_setting("resume") if not config.HOSTED else None
    try:
        row = accounts.AccountResume(request.headers.get("authorization")).read()
        return row["profile"] if row else None
    except Exception:
        return None


def _rule_profile(profile):
    return {"grad_year": profile["education"]["grad_year"]} if profile and (profile.get("education") or {}).get("grad_year") else None


def _record(source, result, ms):
    threading.Thread(target=analytics.record, args=(source, result, ms), daemon=True).start()   # never blocks


@app.post("/api/search")
def do_search(body: SearchIn, request: Request):
    """Search the job index: Gemma reads the query (and an embedding is made) in parallel, then BM25 + semantic
    retrieval fused by RRF, then your filters. No job source is contacted during a search."""
    if limit := observe.limited("preview" if body.preview else "search", request):
        return limit
    if body.use_llm and config.HOSTED:
        try:
            accounts.identity(request.headers.get("authorization"))
        except HTTPException:
            body.use_llm = False
    profile = _profile(request)
    if body.reference_only:                       # the labelled reference list, only when asked for
        return _reference_list(body)
    if body.snapshot:                             # the web UI's response shape
        res = legacy.search(store, body, _rule_profile(profile))
        if not body.preview:
            _record(res["expansion_source"], res, res["timings_ms"]["total"])
        return res
    if not body.query.strip() and not body.keywords:
        return jobindex.browse(body.filters, profile=_rule_profile(profile), page=body.page)
    res = jobindex.search(body.query, body.filters, profile=_rule_profile(profile), page=body.page,
                          use_llm=body.use_llm, keywords_override=body.keywords, ignore_intent=body.ignore_intent)
    _record("llm" if res["understood_by"] not in (None, "rules") else "synonym_map",
            {"match": res["results"], "needs_verification": [], "browse": res.get("browse", False),
             "warnings": [] if not res["index"].get("sources_failed") else ["source"]}, res["timings_ms"]["total"])
    return res


def _reference_list(body):
    from .reference_jobs import ReferenceJobs
    temp = Store(":memory:")
    try:
        f = dict(body.filters or {})
        if f.get("sort") in (None, "relevance"):        # no words to rank by: the next opening date first
            f["sort"] = "opening"
        res = engine.search(temp, ReferenceJobs(), [], f)
    finally:
        temp.db.close()
    return {"facets": res.get("facets"),
            "keywords": [], "browse": True, "expansion_source": "reference", "from_query": {}, "warnings": [],
            "sort_used": f["sort"],
            "page": 1, "page_size": 50, "candidate_ids": [],
            "totals": {k: len(res[k]) for k in ("match", "needs_verification", "rejected")}, **_ranked(res)}


class ChatIn(BaseModel):
    messages: list[dict] = Field(min_length=1, max_length=20)
    filters: dict = {}


@app.post("/api/chat")
def do_chat(body: ChatIn, request: Request):
    if config.HOSTED:
        accounts.identity(request.headers.get("authorization"))
    if limit := observe.limited("search", request):
        return limit
    msgs = [{"role": m.get("role") if m.get("role") in ("user", "assistant") else "user",
             "content": str(m.get("content") or "")[:1000]} for m in body.messages]
    return jobindex.chat(msgs, body.filters, profile=_rule_profile(_profile(request)))


class AssistantIn(BaseModel):
    messages: list[dict] = Field(min_length=1, max_length=20)
    filters: dict = {}


def _valid_filter(key, value):
    try:
        return FiltersIn(**{key: value}).model_dump(exclude_unset=True).get(key)
    except Exception:
        return None


@app.post("/api/assistant")
def do_assistant(body: AssistantIn, request: Request):
    """The chat assistant: a reply and a search plan (words, filters, sort) that the page then runs.
    On the public site it needs a signed-in account."""
    if config.ACCOUNTS or config.HOSTED:
        accounts.identity(request.headers.get("authorization"))
    if not llm.enabled():
        raise HTTPException(503, "The AI assistant isn't set up on this server (no Gemini key).")
    if limit := observe.limited("search", request):
        return limit
    msgs = [{"role": m.get("role") if m.get("role") in ("user", "assistant") else "user",
             "content": str(m.get("content") or "")[:1000]} for m in body.messages]
    return assistant.plan(msgs, body.filters, _profile(request), _valid_filter)


@app.get("/api/job/{jid}")
def get_job(jid: str, request: Request):
    j = jobindex.job(jid, profile=_rule_profile(_profile(request)))
    if not j:
        raise HTTPException(404, "This posting is no longer in the index.")
    return j


@app.get("/api/job/{jid}/verify")
def verify_job(jid: str):
    return jobindex.verify(jid)


def _cron_allowed(request: Request):
    secret = os.getenv("CRON_SECRET", "")
    sent = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not secret or not hmac.compare_digest(sent.encode(), secret.encode()):
        raise HTTPException(401, "Not allowed.")


@app.post("/api/cron/refresh")
def cron_refresh(request: Request):
    """Called hourly by the scheduler (GitHub Actions) with Authorization: Bearer CRON_SECRET."""
    _cron_allowed(request)
    return jobindex.refresh(embed_limit=int(os.getenv("EMBED_PER_RUN", "60")))


@app.post("/api/cron/embed")
def cron_embed(request: Request):
    """One paced step of filling in embeddings; the scheduler calls it a minute apart after a refresh."""
    _cron_allowed(request)
    return jobindex.embed_some(int(os.getenv("EMBED_PER_RUN", "60")))


def _ranked(res: dict, limit: int | None = None, offset: int = 0) -> dict:
    return {k: [card(i) for i in res[k][offset:offset + limit if limit is not None else None]] for k in ("match", "needs_verification", "rejected")}


class RerankIn(BaseModel):
    ids: list[int] = Field(max_length=5000)
    keywords: list[str] = Field(max_length=30)
    browse: bool = False
    from_query: dict = {}       # filters read from the search words, kept until the user drops them


@app.post("/api/rerank")
def rerank(body: RerankIn):
    """Re-apply your filters and sort to the last search's results. No source is contacted, so it is not rate
    limited: changing a filter never costs a search."""
    if not body.keywords and not body.browse:
        raise HTTPException(422, "Provide search keywords or enable browse mode.")
    fq = {k: v for k, v in body.from_query.items() if k in filters.DEFAULTS}
    out = legacy.rerank(store, body.ids, fq)
    return {"candidate_ids": out["candidate_ids"], "from_query": fq,
            "totals": {k: len(out[k]) for k in ("match", "needs_verification", "rejected")},
            **{k: [card(i) for i in out[k]] for k in ("match", "needs_verification", "rejected")}}


@app.get("/api/listing/{lid}")
def listing(lid: int):
    it = store.listing(lid)
    if not it:
        raise HTTPException(404, "Not found")
    ov = store.overrides(it["canonical_url"])
    a = store.application_for_listing(lid)
    return it | {"pay_text": jobindex.pay_text(it["facts"]["pay"]), "overrides": ov, "facts": rules.apply_overrides(it["facts"], ov),
                 "application": tracker.with_flags(a) if a else None}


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
    ev = rules.evaluate(it["facts"], ov, engine.rule_profile(store), engine.prefs_of(store))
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
