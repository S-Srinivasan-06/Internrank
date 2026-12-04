"""Company checks against mocked HTTP (the live run is recorded in HANDOFF.md)."""
import json

import httpx
from fastapi.testclient import TestClient

from app import company, config, main
from app.jobs import jobs
from app.store import Store

import pytest


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Test hosts (*.example) don't resolve; treat them as public, everything else as the real resolver would."""
    def fake(host, port, proto=0):
        if host.endswith(".example"):
            return [(2, 1, 6, "", ("93.184.216.34", port))]
        if host == "evil.example.net":
            return [(2, 1, 6, "", ("10.0.0.5", port))]
        raise OSError("no such host")
    monkeypatch.setattr(company, "RESOLVE", fake)


RDAP_OLD ={"events": [{"eventAction": "registration", "eventDate": "2001-05-01T00:00:00Z"}]}
RDAP_NEW = {"events": [{"eventAction": "registration", "eventDate": "2026-11-01T00:00:00Z"}]}


def client(routes: dict):
    def handler(req):
        key = f"{req.url.host}{req.url.path}"
        if key not in routes:
            return httpx.Response(404)
        status, body = routes[key]
        return httpx.Response(status, json=body) if isinstance(body, (dict, list)) else httpx.Response(status, text=body)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


DIRECT = {"title": "SWE Intern", "company": "Acme Robotics", "url": "https://careers.acme.example/jobs/1",
          "source": "Greenhouse board: acme", "source_type": "direct"}


def test_verified_when_site_old_and_name_matches():
    c = client({"rdap.org/domain/acme.example": (200, RDAP_OLD), "acme.example/robots.txt": (200, "User-agent: *\nAllow: /"),
                "acme.example/careers": (200, '<a href="https://boards.greenhouse.io/acme">Jobs</a>')})
    v = company.verify(DIRECT, c)
    by = {x["check"]: x for x in v["checks"]}
    assert v["verdict"] == "Verified" and v["domain"] == "acme.example"
    assert by["Domain age"]["result"] == "pass" and "2001-05-01" in by["Domain age"]["detail"]
    assert by["Careers page"]["result"] == "pass"
    assert by["Company registry"]["result"] == "unknown"          # never claimed


def test_new_domain_is_not_verified():
    c = client({"rdap.org/domain/acme.example": (200, RDAP_NEW), "acme.example/robots.txt": (404, "")})
    v = company.verify(DIRECT, c)
    assert v["verdict"] == "Unverified" and "under a year old" in {x["check"]: x for x in v["checks"]}["Domain age"]["detail"]


def test_name_mismatch():
    v = company.verify(DIRECT | {"url": "https://jobs.somethingelse.example/1"},
                       client({"rdap.org/domain/somethingelse.example": (200, RDAP_OLD)}))
    assert v["verdict"] == "Mismatch"


def test_robots_disallow_means_no_fetch():
    fetched = []
    def handler(req):
        fetched.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /careers\nDisallow: /jobs")
        if req.url.host == "rdap.org":
            return httpx.Response(200, json=RDAP_OLD)
        return httpx.Response(200, text="should not be fetched")
    v = company.verify(DIRECT, httpx.Client(transport=httpx.MockTransport(handler)))
    assert "/careers" not in fetched and "/jobs" not in fetched
    assert "robots.txt does not allow" in {x["check"]: x for x in v["checks"]}["Careers page"]["detail"]


@pytest.mark.parametrize("url", ["http://192.168.1.10/jobs/1", "https://nas.lan/jobs", "https://evil.example.net/careers",
                                 "http://[::1]/x", "https://intranet/jobs"])
def test_private_hosts_are_never_fetched(url):
    calls = []
    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(200, json=RDAP_OLD)
    v = company.verify(DIRECT | {"url": url}, httpx.Client(transport=httpx.MockTransport(handler)))
    assert v["verdict"] == "Unverified" and v["domain"] is None
    assert not [c for c in calls if "rdap.org" not in c]           # nothing fetched from the posting's host
    assert any("not a public internet domain" in x["detail"] for x in v["checks"])


def test_redirect_off_the_company_site_is_not_followed():
    calls = []
    def handler(req):
        calls.append(f"{req.url.host}{req.url.path}")
        if req.url.host == "rdap.org":
            return httpx.Response(200, json=RDAP_OLD)
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/careers":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        return httpx.Response(404)
    v = company.verify(DIRECT, httpx.Client(transport=httpx.MockTransport(handler)))
    assert "127.0.0.1/admin" not in calls
    assert {x["check"]: x for x in v["checks"]}["Careers page"]["result"] == "unknown"


def test_ats_hosted_posting_never_guesses_a_website():
    v = company.verify({"title": "x", "company": "Palantir", "url": "https://jobs.lever.co/palantir/123",
                        "source": "Lever board: palantir", "source_type": "ats"}, client({}))
    assert v["verdict"] == "Unverified" and v["domain"] is None
    assert any("isn't guessed" in x["detail"] for x in v["checks"])


def test_research_needs_a_key_and_shows_nothing_without_one():
    r = company.research("Acme", brave_key="", gemini_key="")
    assert r == {"available": False, "note": r["note"], "sentences": []}


def test_research_sentences_carry_links_and_unquoted_ones_are_dropped():
    brave = {"web": {"results": [{"title": "Acme", "url": "https://acme.example/about",
                                  "description": "Acme builds <b>warehouse robots</b> and employs 120 people."}]}}
    gem = {"candidates": [{"content": {"parts": [{"text": json.dumps([
        {"sentence": "Acme builds warehouse robots.", "snippet": 0, "quote": "builds warehouse robots"},
        {"sentence": "Acme raised a Series C.", "snippet": 0, "quote": "raised a Series C round"}])}]}}]}
    def handler(req):
        if req.url.host == "api.search.brave.com":
            return httpx.Response(200, json=brave)
        return httpx.Response(200, json=gem)
    r = company.research("Acme", httpx.Client(transport=httpx.MockTransport(handler)), brave_key="k", gemini_key="g")
    assert [s["text"] for s in r["sentences"]] == ["Acme builds warehouse robots."]     # the invented one is gone
    assert r["sentences"][0]["url"] == "https://acme.example/about"
    plain = company.research("Acme", httpx.Client(transport=httpx.MockTransport(handler)), brave_key="k", gemini_key="")
    assert plain["sentences"][0]["text"] == "Acme builds warehouse robots and employs 120 people."


def test_api_runs_in_background_then_serves_from_cache(monkeypatch):
    st = Store(":memory:")
    monkeypatch.setattr(main, "store", st)
    monkeypatch.setattr(company, "profile", lambda listing, client=None: {"verification": {"verdict": "Verified"}})
    from app import engine
    lid = engine.process([{"title": "x", "company": "Acme", "url": "https://acme.example/j/1", "text": "t"}], st, False)[0]
    c = TestClient(main.app)
    first = c.get(f"/api/listing/{lid}/company").json()
    assert first["status"] == "queued"
    jobs.run_pending()
    assert c.get(f"/api/jobs/{first['job_id']}").json()["status"] == "done"
    again = c.get(f"/api/listing/{lid}/company").json()
    assert again["status"] == "done" and again["data"]["verification"]["verdict"] == "Verified"
