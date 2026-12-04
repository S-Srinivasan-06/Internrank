"""Live sources, tested against the documented response shapes of each public job-board API."""
from datetime import date

import httpx
import pytest

from app import config, engine
from app.sources import BoardsProvider, LiveProvider, strip_html
from app.store import Store

TODAY = date(2026, 12, 4)

LEVER = [
    {"id": "a1", "text": "Machine Learning Engineer Intern", "hostedUrl": "https://jobs.lever.co/acme/a1",
     "categories": {"commitment": "Internship", "location": "Bengaluru, India", "team": "ML", "allLocations": ["Bengaluru, India"]},
     "workplaceType": "remote", "country": "IN", "createdAt": 1764806400000,
     "descriptionPlain": "Build LLM evaluation tooling in Python. Remote, open to candidates anywhere in India. Stipend ₹60,000 per month. Apply by 31 Jan 2027.",
     "lists": [{"text": "What you'll do", "content": "<li>Ship agents</li><li>Write evals</li>"}], "additionalPlain": "Equal opportunity employer."},
    {"id": "a2", "text": "Senior Backend Engineer", "hostedUrl": "https://jobs.lever.co/acme/a2",
     "categories": {"commitment": "Full-time", "location": "Remote"}, "descriptionPlain": "LLM platform work."},
]
GREENHOUSE = {"jobs": [
    {"id": 7, "title": "Software Engineering Intern, Summer 2027", "absolute_url": "https://boards.greenhouse.io/beta/jobs/7",
     "location": {"name": "Dublin, Ireland"}, "company_name": "Beta", "application_deadline": "2027-01-15T23:59:00Z",
     "content": "&lt;p&gt;Work on LLM infrastructure. On-site in Dublin. Pay: EUR 3,000 per month.&lt;/p&gt;"},
    {"id": 8, "title": "Backend Engineer, Internationalisation", "absolute_url": "https://boards.greenhouse.io/beta/jobs/8",
     "location": {"name": "Remote"}, "content": "&lt;p&gt;LLM localisation.&lt;/p&gt;"},
]}
ASHBY = {"jobs": [
    {"title": "Research Intern, Agents", "location": "San Francisco", "secondaryLocations": [], "isRemote": False,
     "workplaceType": "OnSite", "employmentType": "Intern", "isListed": True, "jobUrl": "https://jobs.ashbyhq.com/gamma/r1",
     "descriptionPlain": "Agentic LLM research. Must be authorized to work in the United States.",
     "compensation": {"compensationTierSummary": "$9,000 per month"}},
    {"title": "Hidden Intern", "isListed": False, "jobUrl": "https://jobs.ashbyhq.com/gamma/h", "descriptionPlain": "LLM"},
]}

BOARDS = [{"ats": "lever", "slug": "acme", "company": "Acme"},
          {"ats": "greenhouse", "slug": "beta", "company": "Beta"},
          {"ats": "ashby", "slug": "gamma", "company": "Gamma"}]


def client(routes: dict):
    def handler(req: httpx.Request):
        for frag, resp in routes.items():
            if frag in str(req.url):
                return resp(req) if callable(resp) else httpx.Response(200, json=resp)
        return httpx.Response(404, json={"error": "not found"})
    return httpx.Client(transport=httpx.MockTransport(handler))


ALL = {"api.lever.co/v0/postings/acme": LEVER, "boards/beta/jobs": GREENHOUSE, "job-board/gamma": ASHBY}


def test_strip_html_handles_greenhouse_double_escaping():
    assert strip_html("&amp;lt;p&amp;gt;Hi&amp;lt;/p&amp;gt;") == "Hi"


def test_boards_keep_only_internships_that_match_a_keyword():
    p = BoardsProvider(BOARDS, client(ALL), use_cache=False)
    leads = p.search(["LLM intern"])
    titles = {l["title"] for l in leads}
    assert titles == {"Machine Learning Engineer Intern", "Software Engineering Intern, Summer 2027", "Research Intern, Agents"}
    assert "Senior Backend Engineer" not in titles                 # not an internship
    assert "Backend Engineer, Internationalisation" not in titles   # "intern" only inside a longer word
    assert p.warnings == []


def test_board_text_feeds_the_rules_engine():
    store = Store(":memory:")
    res = engine.search(store, LiveProvider(BOARDS, client=client(ALL), use_cache=False), ["LLM intern"], {}, TODAY)
    by = {i["title"]: i for i in res["match"] + res["needs_verification"] + res["rejected"]}
    ml = by["Machine Learning Engineer Intern"]
    assert ml["status"] == "match" and ml["pay_monthly_inr"] == 60000 and ml["is_demo"] == 0
    assert by["Research Intern, Agents"]["status"] == "rejected"            # US work authorisation, no visa
    assert by["Software Engineering Intern, Summer 2027"]["deadline"] == "2027-01-15"


def test_one_broken_board_is_a_warning_not_a_failure():
    boards = BOARDS + [{"ats": "lever", "slug": "nosuchco", "company": "Nope"}]
    p = LiveProvider(boards, client=client(ALL), use_cache=False)
    assert len(p.search(["LLM intern"])) == 3
    assert any("nosuchco" in w for w in p.warnings)


def test_every_source_failing_raises():
    p = LiveProvider([{"ats": "lever", "slug": "nosuchco"}], client=client({}), use_cache=False)
    with pytest.raises(RuntimeError, match="Every live source failed"):
        p.search(["LLM intern"])


def test_no_sources_raises_clear_message():
    with pytest.raises(RuntimeError, match="No live sources"):
        LiveProvider([], "").search(["x"])


def test_settings_api_toggles_demo_and_never_returns_the_key(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    monkeypatch.setattr(main, "store", Store(":memory:"))
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr(config, "BRAVE_API_KEY", "")
    c = TestClient(main.app)
    assert c.get("/api/status").json()["demo_mode"] is False           # live by default
    assert c.put("/api/settings", json={"demo_mode": True}).json()["demo_mode"] is True
    r = c.put("/api/settings", json={"brave_key": "BSA-secret-123"}).json()
    assert r["brave"] is True and "BSA-secret-123" not in str(r)
    assert "BRAVE_API_KEY=BSA-secret-123" in (tmp_path / ".env").read_text()
    r = c.put("/api/settings", json={"boards": [{"ats": "greenhouse", "slug": "Stripe", "company": "Stripe"}]}).json()
    assert r["boards"] == [{"ats": "greenhouse", "slug": "stripe", "company": "Stripe"}]
    assert c.put("/api/settings", json={"boards": [{"ats": "workday", "slug": "x"}]}).status_code == 422
