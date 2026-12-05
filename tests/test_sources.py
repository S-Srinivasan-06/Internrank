"""Live sources, tested against the documented response shapes of each public job-board API."""
from datetime import date

import httpx
import pytest

from eval.eligibility_fixture import BENCHMARK_FILTERS
from app import config, engine, filters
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
    store.set_setting("filters", BENCHMARK_FILTERS)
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


# ---------- structured board fields beat text patterns
def _one(leads, title):
    return next(l for l in leads if l["title"] == title)


def test_lever_structured_salary_mode_and_country_are_used():
    from app import facts, rules
    from app.sources import from_lever
    j = {"id": "s", "text": "Data Science Intern", "hostedUrl": "https://jobs.lever.co/x/s",
         "categories": {"commitment": "Internship", "location": "Remote - India", "allLocations": ["Remote - India"]},
         "workplaceType": "remote", "country": "IN",
         "salaryRange": {"currency": "INR", "interval": "per-month-salary", "min": 45000, "max": 60000},
         "descriptionPlain": "Analytics with Python. Apply by 31 Jan 2027."}
    lead = from_lever([j], "X")[0]
    f = facts.apply_structured(facts.extract(lead["title"], lead["text"], TODAY), lead["structured"], TODAY)
    assert f["pay"]["monthly_inr"] == 45000 and "salaryRange" in f["pay"]["evidence"]
    assert f["location"]["mode"] == "remote" and f["location"]["remote_allowed"] == ["IN"]
    assert rules.evaluate(f)["status"] == "match"


def test_ashby_compensation_and_greenhouse_deadline():
    from app import facts
    from app.sources import from_ashby, from_greenhouse
    a = from_ashby({"jobs": [{"title": "ML Intern", "location": "Zurich", "workplaceType": "OnSite", "isListed": True,
                              "jobUrl": "https://jobs.ashbyhq.com/y/1", "descriptionPlain": "Vision models.",
                              "address": {"postalAddress": {"addressCountry": "Switzerland"}},
                              "compensation": {"summaryComponents": [{"compensationType": "Salary", "interval": "1 MONTH",
                                                                       "currencyCode": "CHF", "minValue": 4000, "maxValue": 4500}]}}]}, "Y")[0]
    f = facts.apply_structured(facts.extract(a["title"], a["text"], TODAY), a["structured"], TODAY)
    assert f["pay"]["monthly_inr"] == 4000 * 97 and f["location"] == f["location"] | {"mode": "onsite", "country": "CH"}
    g = from_greenhouse({"jobs": [{"title": "Intern", "absolute_url": "https://boards.greenhouse.io/z/jobs/1",
                                   "location": {"name": "Pune"}, "application_deadline": "2026-11-30T00:00:00Z", "content": ""}]}, "Z")[0]
    f = facts.apply_structured(facts.extract(g["title"], g["text"], TODAY), g["structured"], TODAY)
    assert f["opening"]["open"] is False and "application_deadline" in f["opening"]["evidence"]


def test_ashby_workplace_type_beats_is_remote():
    """Shape seen on a live Ashby board (4 Dec 2026): Hybrid jobs also carry isRemote=true."""
    from app.sources import from_ashby
    job = {"title": "ML Intern", "location": "San Francisco", "isListed": True, "jobUrl": "https://jobs.ashbyhq.com/y/2",
           "descriptionPlain": "x", "address": {"postalAddress": {"addressCountry": "United States"}}}
    modes = [from_ashby({"jobs": [job | extra]}, "Y")[0]["structured"]["mode"] for extra in (
        {"workplaceType": "Hybrid", "isRemote": True}, {"workplaceType": "Remote", "isRemote": True},
        {"workplaceType": "OnSite", "isRemote": False}, {"workplaceType": None, "isRemote": True},
        {"workplaceType": None, "isRemote": None})]
    assert modes == ["hybrid", "remote", "onsite", "remote", None]


# ---------- your answers
@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    st = Store(":memory:")
    st.set_setting("filters", BENCHMARK_FILTERS)   # these tests check rule outcomes
    monkeypatch.setattr(main, "store", st)
    return TestClient(main.app), st


def _seed(st, text):
    lead = {"title": "LLM Intern", "company": "Q", "url": "https://jobs.lever.co/q/1", "text": text}
    return engine.process([lead], st, demo=False, today=TODAY)[0]


def test_answering_unknowns_moves_listing_and_survives_reruns(api):
    c, st = api
    lid = _seed(st, "Remote, open to candidates anywhere in India. Apply by 20 Jan 2027.")
    assert c.get(f"/api/listing/{lid}").json()["status"] == "needs_verification"      # stipend unknown
    r = c.put(f"/api/listing/{lid}/override", json={"rule": "Stipend", "value": {"monthly_inr": 50000}}).json()
    assert r["status"] == "match" and r["pay_monthly_inr"] == 50000
    stip = next(x for x in r["eval"]["checks"] if x["rule"] == "Stipend")
    assert stip["by_user"] and stip["detail"].startswith("Set by you")
    _seed(st, "Remote, open to candidates anywhere in India. Apply by 20 Jan 2027.")  # next search
    assert st.listing(lid)["status"] == "match"
    assert c.get("/api/flags").json() == []                                       # an unknown is not a misread
    r = c.put(f"/api/listing/{lid}/override", json={"rule": "Stipend", "value": None}).json()
    assert r["status"] == "needs_verification"


def test_correcting_a_decided_check_files_a_misread(api):
    c, st = api
    lid = _seed(st, "Remote, US only. Stipend ₹60,000 per month. Apply by 20 Jan 2027.")
    assert st.listing(lid)["status"] == "rejected"
    r = c.put(f"/api/listing/{lid}/override",
              json={"rule": "Work from India", "value": {"result": "pass"}, "note": "Posting allows India"}).json()
    assert r["status"] == "match"
    fl = c.get("/api/flags").json()
    assert len(fl) == 1 and fl[0]["rule"] == "Work from India" and fl[0]["shown_result"] == "fail"
    assert c.put(f"/api/listing/{lid}/override", json={"rule": "Bogus", "value": {}}).status_code == 422
