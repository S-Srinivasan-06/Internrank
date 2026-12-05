"""Additional discovery feeds. Only a complete employer board establishes a takedown."""
from contextlib import nullcontext
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
import re
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import httpx

from . import net
from .expand import fts_terms, text_has
from .sources import INTERN_RE, _remote_countries, published_at, strip_html

REMOTIVE = "https://remotive.com/api/remote-jobs"
ARBEITNOW = "https://www.arbeitnow.com/api/job-board-api"
JOBICY = "https://jobicy.com/api/jobs"
HN_API = "https://hn.algolia.com/api/v1"
HN_ITEM = "https://news.ycombinator.com/item?id="
FREE_SOURCES = ("Remotive", "Arbeitnow", "Jobicy", "Hacker News")


def _get(client, name, url, **params):
    response = net.get(client, name, url, params=params, retries=0)
    response.raise_for_status()
    return response.json()


def _rows(data, key):
    rows = data[key]
    if not isinstance(rows, list):
        raise ValueError(f"Expected a list in {key}")
    return (row for row in rows if isinstance(row, dict))


def _http_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme in {"https", "http"} and bool(parts.hostname)
                and parts.username is None and not any(c.isspace() or c == "\\" for c in url))
    except (AttributeError, TypeError, ValueError):
        return False


def _lead(source, title, company, url, text, *, kind="", location="", remote=False, posted=None):
    if not all(isinstance(s, str) and s.strip() for s in (title, company, url)) or not _http_url(url):
        return None
    kind = kind if isinstance(kind, str) else ""
    location = location if isinstance(location, str) else ""
    title = strip_html(title)
    company = strip_html(company)
    if not title or not company:
        return None
    lines = [f"Location: {location}." if location else "", "Workplace: Remote." if remote else "",
             f"Employment type: {kind}." if kind else "", strip_html(text if isinstance(text, str) else "")]
    body = "\n".join(filter(None, lines))
    structured = {"mode": "remote", "remote_countries": _remote_countries([location]),
                  "location_field": f"{source} location: {location or 'remote'}"} if remote else {}
    if location:
        structured["locations"] = [location]
    return {"title": title, "company": company, "url": url, "text": body, "source": source,
            "snippet": body[:220], "internship": bool(INTERN_RE.search(title) or INTERN_RE.search(kind)), "structured": structured, "published_at": published_at(posted)}


def _labels(values):
    if isinstance(values, str):
        return values
    return ", ".join(value for value in values if isinstance(value, str)) if isinstance(values, list) else ""


def _remotive(client):
    data = _get(client, "remotive", REMOTIVE)
    return [_lead("Remotive", row.get("title"), row.get("company_name"), row.get("url"),
                  row.get("description"), kind=row.get("job_type") or "",
                  location=row.get("candidate_required_location") or "", remote=True, posted=row.get("publication_date"))
            for row in _rows(data, "jobs")]


def _arbeitnow(client):
    data = _get(client, "arbeitnow", ARBEITNOW)
    return [_lead("Arbeitnow", row.get("title"), row.get("company_name"), row.get("url"),
                  row.get("description"), kind=_labels(row.get("job_types")),
                  location=row.get("location") or "", remote=row.get("remote") is True, posted=row.get("created_at"))
            for row in _rows(data, "data")]


def _jobicy(client):
    data = _get(client, "jobicy", JOBICY, count=100, type="internship")
    if data.get("success") is False:
        raise ValueError("Jobicy declined the request")
    leads = []
    today = datetime.now(timezone.utc).date()
    for row in _rows(data, "jobs"):
        try:
            expiry = date.fromisoformat((row.get("expiryDate") or "")[:10])
        except (TypeError, ValueError):
            expiry = None
        if expiry and expiry < today:
            continue
        leads.append(_lead("Jobicy", row.get("jobTitle"), row.get("companyName"), row.get("url"),
                           row.get("jobDescription") or row.get("jobExcerpt"),
                           kind=_labels(row.get("jobType")), location=row.get("jobGeo") or "",
                           remote=True, posted=row.get("pubDate")))
    return leads


def _hacker_news(client):
    search = _get(client, "hacker_news", f"{HN_API}/search_by_date",
                  query="Who is hiring?", tags="story,author_whoishiring", hitsPerPage=5)
    story = next((row for row in _rows(search, "hits")
                  if str(row.get("title") or "").startswith("Ask HN: Who is hiring?")), None)
    if story is None or not str(story.get("objectID", "")).isdigit():
        raise ValueError("No monthly Who is hiring? thread found")
    data = _get(client, "hacker_news", f"{HN_API}/items/{story['objectID']}")
    leads = []
    for comment in _rows(data, "children"):
        if not str(comment.get("id", "")).isdigit():
            continue
        html = comment.get("text")
        if not isinstance(html, str):
            continue
        # HN separates paragraphs with opening <p> tags.
        body = strip_html(re.sub(r"<p\b[^>]*>", "<br>", html, flags=re.I))
        header = body.split("\n", 1)[0]
        parts = [part.strip() for part in header.split("|")]
        if len(parts) < 2 or len(header) > 400:
            continue
        role = next((part for part in parts[1:] if INTERN_RE.search(part)), "")
        if role:
            leads.append(_lead("Hacker News", role, parts[0], HN_ITEM + str(comment["id"]), body,
                               posted=comment.get("created_at_i")))
    return leads


def _retry_seconds(response):
    if response.status_code != 429:
        return 0
    header = response.headers.get("Retry-After", "")
    if header.isascii() and header.isdecimal():
        return int(header)
    try:
        return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return 0


class PublicFeed:
    """One public feed. Two publishers request a minimum interval between refreshes."""

    def __init__(self, name, fetch, interval=0, client=None):
        self.name, self.fetch, self.interval, self.client = name, fetch, interval, client
        self._lock = Lock()
        self._next_fetch = 0
        self._leads = None

    def search(self, keywords, *, include_jobs=False):
        if self.interval:
            with self._lock:
                now = monotonic()
                if now >= self._next_fetch:
                    self._next_fetch = now + self.interval
                    self._leads = None
                    try:
                        self._leads = self._fetch()
                    except httpx.HTTPStatusError as exc:
                        self._next_fetch = max(self._next_fetch, now + _retry_seconds(exc.response))
                        raise
                leads = self._leads
                if leads is None:
                    raise ValueError("Feed refresh failed and is waiting for the next allowed request")
        else:
            leads = self._fetch()
        terms = [fts_terms(keyword) for keyword in keywords]
        return [lead for lead in leads if (include_jobs or lead.get("internship", True))
                and (not terms or any(text_has(f"{lead['title']} {lead['text']}".lower(), term) for term in terms))]

    def _fetch(self):
        with nullcontext(self.client) if self.client else httpx.Client(timeout=10, follow_redirects=True) as client:
            return [lead for lead in self.fetch(client) if lead is not None]


_public_feeds = (
    PublicFeed("Remotive", _remotive, interval=6 * 3600),
    PublicFeed("Arbeitnow", _arbeitnow),
    PublicFeed("Jobicy", _jobicy, interval=3600),
    PublicFeed("Hacker News", _hacker_news),
)


def free_providers(client=None):
    if client is None:
        return _public_feeds
    return tuple(PublicFeed(feed.name, feed.fetch, feed.interval, client) for feed in _public_feeds)


class SearxngProvider:
    """Query a configured SearXNG instance using its documented JSON interface."""

    name = "SearXNG"

    def __init__(self, base_url, client=None):
        self.base_url = base_url.rstrip("/")
        self.client = client

    def snippets(self, query, limit=10):
        if not _http_url(self.base_url) or any(ch in self.base_url for ch in "?#"):
            raise ValueError("SEARXNG_URL must be an HTTP(S) base URL without credentials or query parameters")
        try:
            with nullcontext(self.client) if self.client else httpx.Client(timeout=10) as client:
                data = _get(client, "searxng", self.base_url + "/search", q=query, format="json")
        except httpx.HTTPStatusError as exc:
            raise ValueError(f"SearXNG returned HTTP {exc.response.status_code}") from exc
        results = []
        for row in _rows(data, "results"):
            url = row.get("url")
            if not isinstance(url, str) or not _http_url(url):
                continue
            title, text = row.get("title"), row.get("content")
            if not isinstance(title, str) or not isinstance(text, str):
                continue
            title, text = strip_html(title), strip_html(text)
            if title and text:
                results.append({"title": title, "text": text, "url": url})
        if not results and data.get("unresponsive_engines"):
            raise ValueError("SearXNG returned no results and reported unavailable engines")
        return results[:limit]

    def search(self, keywords):
        terms = [words for keyword in keywords[:4] if (words := fts_terms(keyword))]
        if not terms:
            return []
        query = " OR ".join(f'"{" ".join(words)}"' for words in terms)
        leads = (_lead(self.name, row["title"], urlsplit(row["url"]).hostname, row["url"], row["text"])
                 for row in self.snippets(f"({query}) (internship OR intern)", limit=30))
        return [lead for lead in leads if lead is not None and lead["internship"]]
