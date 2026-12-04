import httpx
import pytest

from app import net, sources
from app.sources import BoardsProvider

LEVER_JOB = [{"text": "ML Intern", "hostedUrl": "https://jobs.lever.co/acme/1", "categories": {"commitment": "Intern"},
              "descriptionPlain": "LLM work", "workplaceType": "remote"}]


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_retries_with_jitter_then_succeeds():
    calls, sleeps = [], []
    def handler(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={})
    r = net.get(client(handler), "s", "https://x.example/", sleep=sleeps.append)
    assert r.status_code == 200 and len(calls) == 3
    assert len(sleeps) == 2 and 0 <= sleeps[0] <= 0.5 and 0 <= sleeps[1] <= 1.0      # full jitter, growing cap
    assert net.all_stats()["s"]["ok"] == 1


def test_404_is_an_answer_not_an_outage():
    calls = []
    def handler(req):
        calls.append(1)
        return httpx.Response(404)
    assert net.get(client(handler), "s", "https://x.example/", sleep=lambda s: None).status_code == 404
    assert len(calls) == 1 and net.all_stats()["s"]["breaker"] == "closed"


def test_breaker_opens_after_three_failed_calls_and_skips_the_source():
    calls = []
    def handler(req):
        calls.append(1)
        raise httpx.ConnectTimeout("slow")
    c = client(handler)
    for _ in range(3):
        with pytest.raises(httpx.ConnectTimeout):
            net.get(c, "s", "https://x.example/", retries=0, sleep=lambda s: None)
    with pytest.raises(net.SourceOpen):
        net.get(c, "s", "https://x.example/", retries=0)
    assert len(calls) == 3                                     # the 4th call never reached the network
    snap = net.all_stats()["s"]
    assert snap["breaker"] == "open" and 50 <= snap["retry_after_s"] <= 60 and snap["failed"] == 3


def test_board_is_revalidated_with_its_etag(monkeypatch):
    seen = []
    def handler(req):
        seen.append(req.headers.get("if-none-match"))
        if req.headers.get("if-none-match") == 'W/"v1"':
            return httpx.Response(304)
        return httpx.Response(200, json=LEVER_JOB, headers={"etag": 'W/"v1"'})
    p = BoardsProvider([{"ats": "lever", "slug": "acme"}], client(handler))
    first = p.fetch({"ats": "lever", "slug": "acme"})
    t, leads, etag = sources._cache["lever:acme"]
    sources._cache["lever:acme"] = (t - sources.CACHE_SECONDS - 1, leads, etag)     # pretend 15 min passed
    second = p.fetch({"ats": "lever", "slug": "acme"})
    assert seen == [None, 'W/"v1"'] and second == first
    assert net.all_stats()["lever:acme"]["not_modified"] == 1


def test_failing_board_serves_its_last_good_copy(monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    state = {"up": True}
    def handler(req):
        return httpx.Response(200, json=LEVER_JOB) if state["up"] else httpx.Response(502)
    p = BoardsProvider([{"ats": "lever", "slug": "acme"}], client(handler))
    p.fetch({"ats": "lever", "slug": "acme"})
    t, leads, etag = sources._cache["lever:acme"]
    sources._cache["lever:acme"] = (t - sources.CACHE_SECONDS - 1, leads, etag)
    state["up"] = False
    assert p.fetch({"ats": "lever", "slug": "acme"}) == leads
    assert "using the copy from" in p.warnings[0]
