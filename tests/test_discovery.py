import httpx
import pytest

from app import company, config, discovery, engine, net
from app.providers import live_provider
from app.store import Store


def mock_client(routes, seen):
    def handle(request):
        seen.append(request)
        data = routes.get((request.url.host, request.url.path))
        if isinstance(data, httpx.Response):
            return data
        return httpx.Response(200, json=data) if data is not None else httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handle))


def test_default_live_search_normalises_and_attributes_all_public_feeds(monkeypatch):
    monkeypatch.setattr(config, "BRAVE_API_KEY", "")
    monkeypatch.setattr(config, "SEARXNG_URL", "")
    routes = {
        ("remotive.com", "/api/remote-jobs"): {"jobs": [
            {"title": "Backend Developer", "company_name": "Remotive Co", "job_type": "internship",
             "url": "https://remotive.com/remote-jobs/dev/1", "description": "<p>Work on <b>Python</b>.</p>",
             "candidate_required_location": "India"},
            {"title": "Senior Backend Developer", "company_name": "Other",
             "url": "https://remotive.com/remote-jobs/dev/2", "description": "Mentor Python interns."},
        ]},
        ("www.arbeitnow.com", "/api/job-board-api"): {"data": [
            {"title": "Python Intern", "company_name": "Arbeit Co", "remote": False, "location": "Berlin",
             "job_types": [], "url": "https://www.arbeitnow.com/jobs/1", "description": "Python engineering"},
            {"title": "Python Intern", "company_name": "Invalid", "url": "javascript:alert(1)"},
        ]},
        ("jobicy.com", "/api/jobs"): {"success": True, "nextCursor": None, "jobs": [
            {"jobTitle": "Software Engineering Intern", "companyName": "Jobicy Co",
             "jobType": ["Internship"], "url": "https://jobicy.com/jobs/1",
             "jobDescription": "<p>Python APIs</p>", "jobGeo": "Anywhere", "expiryDate": None},
            {"jobTitle": "Python Intern", "companyName": "Expired", "url": "https://jobicy.com/jobs/2",
             "jobType": ["Internship"], "expiryDate": "2025-01-01"},
        ]},
        ("hn.algolia.com", "/api/v1/search_by_date"): {"hits": [
            {"title": "Ask HN: Who wants to be hired?", "objectID": "80"},
            {"title": "Ask HN: Who is hiring? (December 2026)", "objectID": "100"},
        ]},
        ("hn.algolia.com", "/api/v1/items/100"): {"children": [
            {"id": 42, "text": "HN Co | Software Intern | REMOTE<p>Build Python services.",
             "author": "not-the-employer"},
            {"id": 43, "text": "Other Co | Senior Python Engineer<p>Mentor interns.",
             "children": [{"id": 44, "text": "Nested Co | Python Intern"}]},
            {"id": 45, "text": None},
        ]},
    }
    seen = []
    with mock_client(routes, seen) as client:
        provider = live_provider([], client)
        store = Store(":memory:")
        result = engine.search(store, provider, ["Python"])
        leads = {store.listing(i)["source"]: store.listing(i) for i in result["candidate_ids"]}
        assert set(leads) == {"Remotive", "Arbeitnow", "Jobicy", "Hacker News"}
        assert all(lead["source_type"] == "aggregator" for lead in leads.values())
        assert leads["Remotive"]["url"] == "https://remotive.com/remote-jobs/dev/1"
        assert leads["Remotive"]["facts"]["location"]["remote_allowed"] == ["IN"]
        assert "<b>" not in leads["Remotive"]["text"]
        assert leads["Jobicy"]["url"] == "https://jobicy.com/jobs/1"
        assert leads["Hacker News"]["url"] == "https://news.ycombinator.com/item?id=42"
        assert leads["Hacker News"]["company"] == "HN Co"
        assert not result["warnings"]
        assert next(r for r in seen if r.url.host == "jobicy.com").url.params["type"] == "internship"
        assert next(r for r in seen if r.url.path.endswith("search_by_date")).url.params["tags"] == \
            "story,author_whoishiring"

        assert {lead["source"] for lead in provider.search(["backend developer"])} == {"Remotive"}
        assert [r.url.host for r in seen].count("remotive.com") == 1
        assert [r.url.host for r in seen].count("jobicy.com") == 1
        assert [r.url.host for r in seen].count("www.arbeitnow.com") == 2
        assert net.all_stats()["hacker_news"]["ok"] == 4


def test_rate_limited_feed_waits_for_retry_after_and_never_reuses_a_failed_snapshot(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(discovery, "monotonic", lambda: now[0])
    requests = []

    def fetch(client):
        requests.append(now[0])
        response = httpx.Response(429, headers={"Retry-After": "7200"}, request=httpx.Request("GET", discovery.JOBICY))
        if len(requests) == 1:
            return [{"title": "Python Intern", "text": "Python"}]
        if len(requests) == 2:
            response.raise_for_status()
        return []

    feed = discovery.PublicFeed("Jobicy", fetch, interval=3600)
    assert len(feed.search(["Python"])) == 1
    now[0] += 3600
    with pytest.raises(httpx.HTTPStatusError):
        feed.search(["Python"])
    now[0] += 3600
    with pytest.raises(ValueError, match="waiting for the next allowed request"):
        feed.search(["Python"])
    now[0] += 3600
    assert feed.search(["Python"]) == []
    assert requests == [100, 3700, 10900]


def test_searxng_job_search_and_company_research_share_json_client(monkeypatch):
    monkeypatch.setattr(config, "SEARXNG_URL", "http://127.0.0.1:8080")
    seen = []
    data = {"results": [
        {"title": "Python Intern", "url": "https://acme.example/jobs/intern", "content": "<b>Acme</b> builds APIs."},
        {"title": "Python Intern", "url": "javascript:alert(1)", "content": "Invalid URL"},
        {"title": "About Acme", "url": "https://acme.example/about", "content": "Open positions and company history."},
    ]}
    with mock_client({("127.0.0.1", "/search"): data}, seen) as client:
        provider = discovery.SearxngProvider(config.SEARXNG_URL, client)
        leads = provider.search(["Python intern"])
        cited = company.research("Acme", client, brave_key="would-otherwise-use-brave", gemini_key="")
    assert len(leads) == 1 and leads[0]["source"] == "SearXNG"
    assert leads[0]["text"] == "Acme builds APIs."
    assert cited["sentences"][1]["url"] == "https://acme.example/about"
    assert all(req.url.params["format"] == "json" for req in seen)
    assert seen[0].url.params["q"] == '("python") (internship OR intern)'
    assert seen[1].url.params["q"] == '"Acme" company about'


def test_search_snippet_cannot_replace_employer_board_record():
    link = "https://jobs.lever.co/acme/1"
    board = {"url": link, "title": "Python Intern", "company": "Acme", "text": "Short board text",
             "source": "Lever board: acme"}
    snippet = board | {"text": "Long search snippet " * 20, "source": "SearXNG"}
    store = Store(":memory:")
    ident, = engine.process([board, snippet], store, demo=False)
    assert store.listing(ident)["source"] == board["source"]
    assert engine.process([snippet], store, demo=False) == [ident]
    assert store.listing(ident)["text"] == board["text"]


def test_feed_failure_is_local_to_the_source(monkeypatch):
    monkeypatch.setattr(config, "BRAVE_API_KEY", "")
    monkeypatch.setattr(config, "SEARXNG_URL", "")
    routes = {
        ("remotive.com", "/api/remote-jobs"): httpx.Response(503),
        ("www.arbeitnow.com", "/api/job-board-api"): {"data": []},
        ("jobicy.com", "/api/jobs"): {"jobs": []},
    }
    with mock_client(routes, []) as client:
        provider = live_provider([], client)
        assert provider.search(["Python intern"]) == []
        assert any(w.startswith("Remotive: HTTP 503") for w in provider.warnings)
        assert any(w.startswith("Hacker News: ") for w in provider.warnings)
        assert net.all_stats()["remotive"]["failed"] == 1



def test_broad_developer_query_includes_regular_jobs_and_keeps_role_alternatives():
    from app import expand, sources

    query = "developer jobs, can be ai ml backend java python research"
    terms = expand.search_terms(query, expand.local_expand(query))
    assert len(terms) > 10
    assert {"machine learning", "backend", "Java", "Python", "research"}.issubset(terms)
    assert not expand.text_has("air traffic intern", expand.fts_terms("AI intern"))
    assert not expand.text_has("JavaScript intern", expand.fts_terms("Java intern"))
    assert not expand.includes_jobs("Python internship jobs")
    provider = sources.BoardsProvider([{"ats": "lever", "slug": "acme"}])
    provider.fetch = lambda board: [
        {"title": "Java Engineer", "text": "Spring Boot", "url": "https://example.test/java"},
        {"title": "Python Intern", "text": "Python", "url": "https://example.test/python"},
        {"title": "Office Manager", "text": "Facilities", "url": "https://example.test/office"},
    ]
    assert [row["title"] for row in provider.search(terms, include_jobs=expand.includes_jobs(query))] == [
        "Java Engineer", "Python Intern"
    ]
    assert [row["title"] for row in provider.search(terms)] == ["Python Intern"]
