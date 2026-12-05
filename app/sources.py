"""Live sources.

Employer job boards: the public, documented job-board APIs that Greenhouse, Lever and Ashby
publish for each company. No key, no scraping: the same JSON the company's own careers page uses.
Public discovery feeds and optional web search are configured at the app and CLI entry points.

Each source fails on its own. A broken board shows up as a warning, and the other sources still run.
"""
import html
import re
import time
from datetime import datetime, timezone

import httpx

from . import config, net
from .expand import fts_terms, text_has

ATS = ("greenhouse", "lever", "ashby")
DEFAULT_BOARDS = [  # slugs checked against the live APIs on 4 Dec 2026; edit them in the Sources panel
    {"ats": "lever", "slug": "palantir", "company": "Palantir"},
    {"ats": "greenhouse", "slug": "stripe", "company": "Stripe"},
    {"ats": "ashby", "slug": "openai", "company": "OpenAI"},
]
# Structured fields (salary range, workplace type, country, deadline) are passed through as
# lead["structured"] and override the text patterns: see facts.apply_structured.
INTERN_RE = re.compile(r"\bintern(ship)?s?\b|\bco-?op\b|\bapprentice(ship)?\b|\bresiden(cy|t)\b|\bfellowship\b|\btrainee\b", re.I)
# No time-based cache: a posting can be listed and taken down within minutes, so every search asks every board for
# its current list. To keep that cheap, the last response's ETag is sent as If-None-Match: the board itself answers
# 304 (empty body) when nothing changed, so freshness is confirmed by the source on every search (checked live on
# 4 Dec 2026: 0 bytes instead of 5.9-15.4 MB). If a board fails, its results are left out with a warning; an old
# copy is never shown as current.
# key -> (fetched_at, leads, etag): kept only so a 304 can reuse the body the board says is unchanged.
_cache: dict[str, tuple[float, list[dict], str | None]] = {}


def strip_html(s: str | None) -> str:
    s = html.unescape(html.unescape(s or ""))          # Greenhouse double-escapes content
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", s))
    return "\n".join(l.strip() for l in s.split("\n")).strip()


def _workplace(w: str | None) -> str:
    return {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "on-site": "On-site"}.get((w or "").lower(), "")


def _header(location: str, workplace: str, extra: list[str]) -> str:
    bits = [f"Location: {location}." if location else "", f"Workplace: {workplace}." if workplace else ""] + extra
    return " ".join(b for b in bits if b)


def published_at(value, *, milliseconds=False):
    try:
        if isinstance(value, (int, float)):
            stamp = datetime.fromtimestamp(value / (1000 if milliseconds else 1), tz=timezone.utc)
        else:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def _ms_date(ms) -> str:
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%d %b %Y")
    except Exception:
        return ""


LEVER_PERIOD = {"per-month-salary": "month", "per-year-salary": "year", "per-hour-wage": "hour",
                "per-week-salary": "week", "per-day-wage": "day"}
ASHBY_PERIOD = {"1 MONTH": "month", "1 YEAR": "year", "1 HOUR": "hour", "1 WEEK": "week", "1 DAY": "day"}
MODE = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite"}


def _remote_countries(locations: list[str]) -> set[str] | None:
    """For a remote job, the countries named in its location fields, if every location names one."""
    from .facts import COUNTRY_WORDS, country_code
    found = set()
    for loc in filter(None, locations):
        low = loc.lower()
        c = next((code for code, pat in COUNTRY_WORDS.items() if re.search(pat, low)), None) or \
            country_code(loc.split(",")[-1].replace("Remote", "").strip(" -"))
        if not c:
            return None
        found.add(c)
    return found or None


# ---------- normalisers: API JSON -> raw lead {title, company, url, text, source, snippet}
def from_lever(data: list, company: str) -> list[dict]:
    out = []
    for j in data:
        c = j.get("categories") or {}
        sal = j.get("salaryRange") or {}
        per = LEVER_PERIOD.get(sal.get("interval"), (sal.get("interval") or "").replace("per-", ""))
        pay = f"Salary: {sal.get('currency', '')} {sal.get('min')} to {sal.get('max')} per {per}." if sal.get("min") else ""
        lists = "\n".join(f"{l.get('text', '')}:\n{strip_html(l.get('content'))}" for l in j.get("lists") or [])
        head = _header(", ".join(c.get("allLocations") or [c.get("location") or ""]), _workplace(j.get("workplaceType")),
                       [f"Commitment: {c.get('commitment')}." if c.get("commitment") else "", pay,
                        f"Posted {_ms_date(j['createdAt'])}." if j.get("createdAt") else ""])
        text = "\n".join(x for x in [head, j.get("descriptionPlain", ""), lists, j.get("additionalPlain", "")] if x)
        mode = MODE.get((j.get("workplaceType") or "").lower())
        locs = c.get("allLocations") or [c.get("location") or ""]
        st = {"mode": mode, "country": j.get("country"), "locations": locs,
              "location_field": "Lever field location: " + ", ".join(locs)}
        if mode == "remote":
            st["remote_countries"] = _remote_countries(locs)
        if sal.get("min") and LEVER_PERIOD.get(sal.get("interval")):
            st["pay"] = {"amount": float(sal["min"]), "currency": sal.get("currency"), "period": LEVER_PERIOD[sal["interval"]],
                         "field": "Lever field salaryRange"}
        out.append({"title": j.get("text", ""), "company": company, "url": j.get("hostedUrl", ""),
                    "published_at": published_at(j.get("createdAt"), milliseconds=True),
                    "text": text, "commitment": c.get("commitment", ""), "structured": st})
    return out


def _location_country(name: str) -> str | None:
    """The one country a board's location field names ("Zurich, CH", "Dublin, IE"); None if several or unknown."""
    from .facts import COUNTRY_WORDS, country_code
    found = set()
    for part in filter(None, (p.strip() for p in re.split(r"[;|/]| or ", name or ""))):
        low = part.lower()
        code = next((c for c, pat in COUNTRY_WORDS.items() if re.search(pat, low)), None) or             country_code(low.split(",")[-1].strip())
        if code:
            found.add(code)
    return found.pop() if len(found) == 1 else None


def from_greenhouse(data: dict, company: str) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        dl = j.get("application_deadline")
        head = _header((j.get("location") or {}).get("name", ""), "",
                       [f"Apply by {dl[:10]}." if dl else ""])
        st = {"deadline": dl, "deadline_field": "Greenhouse field application_deadline"} if dl else {}
        if country := _location_country((j.get("location") or {}).get("name", "")):
            st["country"] = country
        st["locations"] = [(j.get("location") or {}).get("name", "")]
        out.append({"title": j.get("title", ""), "company": j.get("company_name") or company,
                    "url": j.get("absolute_url", ""), "text": head + "\n" + strip_html(j.get("content")), "commitment": "",
                    "structured": st})
    return out


def from_ashby(data: dict, company: str) -> list[dict]:
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        workplace = _workplace(j.get("workplaceType")) or ("Remote" if j.get("isRemote") else "")
        head = _header(", ".join(l for l in locs if l), workplace,
                       [f"Employment type: {j.get('employmentType')}." if j.get("employmentType") else "",
                        f"Compensation: {comp}." if comp else ""])
        from .facts import country_code
        # workplaceType wins: live boards send isRemote=true on Hybrid jobs too (616 of 616 on OpenAI's, 4 Dec 2026)
        mode = MODE.get((j.get("workplaceType") or "").lower()) or ("remote" if j.get("isRemote") else None)
        addr = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        st = {"mode": mode, "country": country_code(addr), "locations": [l for l in locs if l],
              "location_field": "Ashby field location: " + ", ".join(l for l in locs if l)}
        if mode == "remote":
            st["remote_countries"] = _remote_countries([l for l in locs if l])
        for comp in (j.get("compensation") or {}).get("summaryComponents") or []:
            if comp.get("compensationType") == "Salary" and comp.get("minValue") and ASHBY_PERIOD.get(comp.get("interval")):
                st["pay"] = {"amount": float(comp["minValue"]), "currency": comp.get("currencyCode"),
                             "period": ASHBY_PERIOD[comp["interval"]], "field": "Ashby field compensation"}
                break
        out.append({"title": j.get("title", ""), "company": company, "url": j.get("jobUrl", ""), "published_at": published_at(j.get("publishedAt")),
                    "text": head + "\n" + (j.get("descriptionPlain") or strip_html(j.get("descriptionHtml"))),
                    "commitment": j.get("employmentType", ""), "structured": st})
    return out


URLS = {
    "lever": ("https://api.lever.co/v0/postings/{slug}", {"mode": "json"}, from_lever),
    "greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", {"content": "true"}, from_greenhouse),
    "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{slug}", {"includeCompensation": "true"}, from_ashby),
}


class BoardsProvider:
    """Fetches each configured employer board fresh on every search (revalidated by ETag) and keeps internship postings
    that contain at least one search keyword."""
    name = "boards"

    def __init__(self, boards: list[dict], client: httpx.Client | None = None, use_cache: bool = True):
        self.boards = boards
        self.client = client or httpx.Client(timeout=20, follow_redirects=True,
                                             headers={"User-Agent": "InternRank/1.0 (local job search)"})
        self.use_cache = use_cache
        self.warnings: list[str] = []
        self.counts: dict[str, int] = {}
        self.board_lists: dict[str, set[str]] = {}

    def fetch(self, b: dict) -> list[dict]:
        key = f"{b['ats']}:{b['slug']}"
        cached = _cache.get(key) if self.use_cache else None
        url, params, norm = URLS[b["ats"]]
        headers = {"If-None-Match": cached[2]} if cached and cached[2] else {}
        r = net.get(self.client, key, url.format(slug=b["slug"]), params=params, headers=headers)
        if r.status_code == 304 and cached:      # the board confirms nothing changed since our copy
            _cache[key] = (time.time(), cached[1], cached[2])
            return cached[1]
        if r.status_code == 404:
            raise ValueError(f"no {b['ats'].title()} board called '{b['slug']}'")
        r.raise_for_status()
        leads = norm(r.json(), b.get("company") or b["slug"].title())
        if self.use_cache:
            _cache[key] = (time.time(), leads, r.headers.get("etag"))
        return leads

    def search(self, keywords: list[str], *, include_jobs=False) -> list[dict]:
        self.warnings.clear()
        self.counts.clear()
        self.board_lists.clear()
        out = []
        for b in self.boards:
            label = f"{b.get('company') or b['slug']} ({b['ats'].title()})"
            try:
                leads = self.fetch(b)
            except Exception as e:
                self.warnings.append(f"{label}: {e}")
                continue
            # the board's full current list: stored postings from this board that are missing get marked removed
            self.board_lists[f"{b['ats'].title()} board: {b['slug']}"] = {l["url"] for l in leads}
            candidates = leads if include_jobs else [l for l in leads if INTERN_RE.search(l["title"]) or INTERN_RE.search(l.get("commitment") or "")]
            hits = [l for l in candidates
                    if not keywords or any(text_has(f"{l['title']} {l['text']}".lower(), fts_terms(k)) for k in keywords)]
            self.counts[label] = len(hits)
            out += [{**l, "source": f"{b['ats'].title()} board: {b['slug']}", "snippet": l["text"][:220]} for l in hits]
        return out


class LiveProvider:
    """Compose employer boards and discovery providers, isolating failures per source."""
    name = "live"

    def __init__(self, boards: list[dict], brave_key: str = "", client: httpx.Client | None = None,
                 use_cache=True, *, extra_sources=()):
        from .providers import BraveProvider
        self.parts = [BoardsProvider(boards, client, use_cache)] if boards else []
        self.parts.extend(extra_sources)
        self.include_jobs = False
        if brave_key:
            self.parts.append(BraveProvider(brave_key, client))
        self.warnings: list[str] = []

    def search(self, keywords: list[str]) -> list[dict]:
        self.warnings.clear()
        if not self.parts:
            raise RuntimeError("No live sources. Add an employer board or a Brave Search key in Sources.")
        from .discovery import PublicFeed
        out, ok = [], 0
        for p in self.parts:
            try:
                out += p.search(keywords, include_jobs=self.include_jobs) if isinstance(p, (BoardsProvider, PublicFeed)) else p.search(keywords)
                ok += len(p.boards) - len(p.warnings) if isinstance(p, BoardsProvider) else 1
            except Exception as e:
                self.warnings.append(f"{p.name}: {e}")
            self.warnings += getattr(p, "warnings", [])
        if ok == 0:
            raise RuntimeError("Every live source failed: " + "; ".join(self.warnings))
        return out
