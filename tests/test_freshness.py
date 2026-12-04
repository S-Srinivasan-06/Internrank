"""Freshness: postings taken down from their board are marked removed; the query's own words set filters."""
from datetime import date

import httpx
from fastapi.testclient import TestClient

from app import engine, expand, main
from app.sources import LiveProvider
from app.store import Store

TODAY = date(2026, 12, 4)


def job(n, title=None):
    # distinct titles: two postings with the same title and company are deduplicated into one by design
    return {"text": title or f"Software Engineer Intern, Team {n}", "hostedUrl": f"https://jobs.lever.co/acme/{n}", "categories": {"commitment": "Intern"},
            "descriptionPlain": "Python backend work.", "workplaceType": "remote"}


def provider(jobs):
    return LiveProvider([{"ats": "lever", "slug": "acme", "company": "Acme"}],
                        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=jobs))))


def test_posting_taken_down_is_marked_removed_and_unmarked_if_it_returns():
    st = Store(":memory:")
    engine.search(st, provider([job(1), job(2)]), ["software engineer"], {}, TODAY)
    assert {st.listing(i)["gone_at"] for i in st.listing_ids()} == {None}
    engine.search(st, provider([job(1)]), ["software engineer"], {}, TODAY)      # job 2 was taken down
    gone = {st.listing(i)["url"]: st.listing(i)["gone_at"] for i in st.listing_ids()}
    assert gone["https://jobs.lever.co/acme/1"] is None and gone["https://jobs.lever.co/acme/2"]
    engine.search(st, provider([job(1), job(2)]), ["software engineer"], {}, TODAY)  # re-posted
    assert all(st.listing(i)["gone_at"] is None for i in st.listing_ids())


def test_removed_postings_are_hidden_from_the_inbox_by_default(monkeypatch):
    st = Store(":memory:")
    monkeypatch.setattr(main, "store", st)
    engine.search(st, provider([job(1), job(2)]), ["software engineer"], {}, TODAY)
    engine.search(st, provider([job(1)]), ["software engineer"], {}, TODAY)
    c = TestClient(main.app)
    assert c.get("/api/listings").json()["total"] == 1
    c.put("/api/filters", json={"hide_removed": False})
    items = c.get("/api/listings").json()["items"]
    assert len(items) == 2 and sum(1 for i in items if i["gone_at"]) == 1


def test_a_failed_board_does_not_mark_anything_removed():
    st = Store(":memory:")
    engine.search(st, provider([job(1)]), ["software engineer"], {}, TODAY)
    broken = LiveProvider([{"ats": "lever", "slug": "acme"}, {"ats": "lever", "slug": "other"}],
                          client=httpx.Client(transport=httpx.MockTransport(
                              lambda r: httpx.Response(404) if "acme" in str(r.url) else httpx.Response(200, json=[]))))
    engine.search(st, broken, ["software engineer"], {}, TODAY)
    assert all(st.listing(i)["gone_at"] is None for i in st.listing_ids())


def test_query_words_become_filters():
    assert expand.intent("remote sde") == {"work_mode": "remote"}
    assert expand.intent("backend intern in Bengaluru, paid") == {"country": "india", "paid_only": True}
    assert expand.intent("remote ML intern from India") == {"work_mode": "remote", "remote_india": True}
    assert expand.intent("hybrid data science") == {"work_mode": "hybrid"}
    assert expand.intent("research internship") == {}
    assert expand.fts_terms("remote sde") == ["sde"]                      # still not matched as text


def test_remote_in_the_query_narrows_this_search_only(monkeypatch, tmp_path):
    from app import config, jobindex
    from app.sources import from_lever
    monkeypatch.setattr(main, "store", Store(":memory:"))
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(jobindex, "store", lambda: jobindex.LocalStore(tmp_path / "idx.db"))
    monkeypatch.setattr(jobindex, "INDEX", jobindex.Index())
    leads = [l | {"source": "Lever board: acme"} for l in from_lever([job(1) | {"workplaceType": "onsite"}, job(2)], "Acme")]
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("Lever board: acme", lambda: leads)])
    jobindex.refresh(boards=[], embed_limit=0)
    c = TestClient(main.app)
    r = c.post("/api/search", json={"query": "remote software engineer", "use_llm": False}).json()
    assert r["from_query"] == {"work_mode": "remote"}
    assert [i["url"] for i in r["results"]] == ["https://jobs.lever.co/acme/2"]
    every = c.post("/api/search", json={"query": "remote software engineer", "use_llm": False,
                                         "ignore_intent": True}).json()
    assert every["total"] == 2                                             # "Ignore" brings the on-site one back
    assert c.get("/api/filters").json()["filters"]["work_mode"] == "any"   # saved filters untouched
