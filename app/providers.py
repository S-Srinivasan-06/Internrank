"""Search providers. Both return raw leads: title, company, url, text, source.

A lead is not proof that a job is live or eligible; the rules engine decides that from the text,
and anything the text does not state stays unknown.
"""
import json
import re
from pathlib import Path

import httpx

from .facts import next_summer
from . import config, net
from .canon import host_of
from .expand import fts_terms, text_has

FIXTURES = Path(__file__).parent / "fixtures" / "listings.json"


class DemoProvider:
    """Fixture listings, labelled as demo data everywhere they appear."""
    name = "demo"

    def __init__(self, path: Path = FIXTURES):
        self.items = json.loads(path.read_text(encoding="utf-8"))

    def search(self, keywords: list[str]) -> list[dict]:
        # Behaves like a search engine: return listings that contain every term of at least one keyword.
        out = []
        for it in self.items:
            blob = f"{it['title']} {it['text']}".lower()
            if not keywords or any(text_has(blob, fts_terms(k)) for k in keywords):
                out.append({**it, "source": "demo fixture", "snippet": it["text"][:220]})
        return out


class BraveProvider:
    """Brave Web Search API. One request per keyword (at most 4), free-tier friendly."""
    name = "brave"
    URL = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: str = None, client: httpx.Client | None = None):
        self.key = api_key or config.BRAVE_API_KEY
        self.client = client or httpx.Client(timeout=15)

    def search(self, keywords: list[str]) -> list[dict]:
        out = []
        for kw in keywords[:4]:
            q = f'"{kw}" (internship OR intern) {next_summer()} stipend'
            r = net.get(self.client, "brave", self.URL, params={"q": q, "count": 20, "extra_snippets": "true"},
                        headers={"X-Subscription-Token": self.key, "Accept": "application/json"})
            r.raise_for_status()
            for res in r.json().get("web", {}).get("results", []):
                text = " ".join([res.get("description", "")] + res.get("extra_snippets", []))
                text = re.sub(r"<[^>]+>", "", text)
                title = re.sub(r"<[^>]+>", "", res.get("title", ""))
                company = (res.get("profile") or {}).get("name") or host_of(res["url"])
                out.append({"title": title, "company": company, "url": res["url"], "text": text,
                            "source": f"Brave search: {kw}", "snippet": text[:220]})
        return out


def live_config(store) -> dict:
    from .sources import DEFAULT_BOARDS
    return {"demo": store.get_setting("demo_mode", config.DEMO_MODE),
            "boards": store.get_setting("boards", DEFAULT_BOARDS)}


def live_provider(boards, client=None, *, include_reference=False):
    from .discovery import SearxngProvider, free_providers
    from .sources import LiveProvider

    sources = list(free_providers(client))
    if include_reference:
        from .reference_jobs import ReferenceJobs
        sources.append(ReferenceJobs())
    if config.SEARXNG_URL:
        sources.append(SearxngProvider(config.SEARXNG_URL, client))
    return LiveProvider(boards, config.BRAVE_API_KEY, client, extra_sources=sources)


def get_provider(store):
    """Demo fixtures or live employer boards and discovery feeds."""
    c = live_config(store)
    return DemoProvider() if c["demo"] else live_provider(c["boards"])
