"""Filters replace the fixed hard rules: nothing is hidden by default, every rule and many plain filters are opt-in."""
import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from eval.eligibility_fixture import BENCHMARK_FILTERS
from app import config, engine, expand, filters, main, rules
from app.providers import DemoProvider
from app.store import Store

TODAY = date(2026, 12, 4)
FIX = {f["id"]: f for f in json.load(open("app/fixtures/listings.json", encoding="utf-8"))}


@pytest.fixture
def api(monkeypatch, tmp_path):
    st = Store(":memory:")
    monkeypatch.setattr(main, "store", st)
    monkeypatch.setattr(config, "TRACKER_PATH", tmp_path / "a.xlsx")
    return TestClient(main.app), st


def by_title(st, start):
    return next(st.listing(i) for i in st.listing_ids() if st.listing(i)["title"].startswith(start))


def test_no_rule_hides_anything_by_default():
    st = Store(":memory:")
    ids = engine.process(DemoProvider().items, st, True, TODAY)
    assert {st.listing(i)["status"] for i in ids} == {"match"}
    unpaid = by_title(st, "AI Agent Engineering Intern")         # US-only remote: rejected under the old rules
    assert any(c["result"] == "fail" and not c["active"] for c in unpaid["eval"]["checks"])   # still shown as a fact


def test_explicit_eligibility_choices_match_stored_results():
    st = Store(":memory:")
    st.set_setting("filters", BENCHMARK_FILTERS)
    engine.process(DemoProvider().items, st, True, TODAY)
    for i in st.listing_ids():
        it = st.listing(i)
        fid = next(k for k, f in FIX.items() if f["title"] == it["title"])
        old = rules.evaluate(it["facts"], prefs=BENCHMARK_FILTERS)["status"]
        assert rules.evaluate(it["facts"])["status"] == "match"
        assert it["status"] == old, fid


def test_each_rule_filter_turns_one_check_on():
    f = engine.facts.extract("ML Intern", "Unpaid remote internship, open worldwide. Apply by 28 Feb 2027.", TODAY)
    assert rules.evaluate(f, prefs=filters.DEFAULTS)["status"] == "match"
    assert rules.evaluate(f, prefs=filters.DEFAULTS | {"paid_only": True})["status"] == "rejected"
    g = engine.facts.extract("ML Intern", "Remote internship. Stipend ₹30,000 per month. Apply by 28 Feb 2027.", TODAY)
    assert rules.evaluate(g, prefs=filters.DEFAULTS | {"min_stipend_engineering": 25000})["status"] == "match"
    assert rules.evaluate(g, prefs=filters.DEFAULTS | {"min_stipend_engineering": 35000})["status"] == "rejected"
    # remote but countries not stated: unknown on an active filter -> to verify, or hidden in strict mode
    assert rules.evaluate(g, prefs=filters.DEFAULTS | {"remote_india": True})["status"] == "needs_verification"
    assert rules.evaluate(g, prefs=filters.DEFAULTS | {"remote_india": True, "strict": True})["status"] == "rejected"


def test_pay_stated_only_hides_unknown_pay():
    f = engine.facts.extract("ML Intern", "Remote internship, open worldwide. Apply by 28 Feb 2027.", TODAY)
    assert rules.evaluate(f, prefs=filters.DEFAULTS)["status"] == "match"
    ev = rules.evaluate(f, prefs=filters.DEFAULTS | {"pay_stated_only": True})
    assert ev["status"] == "rejected" and "pay stated" in [c for c in ev["checks"] if c["rule"] == "Stipend"][0]["detail"]


ITEM = {"id": 1, "title": "Backend Intern", "company": "Acme Robotics", "text": "Python APIs. No crypto.",
        "source_type": "ats", "deadline": "2026-12-20", "first_seen": "2026-12-01T00:00:00+00:00",
        "facts": {"location": {"mode": "onsite", "country": "IN", "remote_allowed": None}, "role_type": "engineering"}}


@pytest.mark.parametrize("pref,keep", [
    ({}, True),
    ({"work_mode": "remote"}, False), ({"work_mode": "in_person"}, True), ({"work_mode": "hybrid"}, False),
    ({"role_type": "research"}, False), ({"country": "india"}, True), ({"country": "outside_india"}, False),
    ({"source_types": ["direct"]}, False), ({"source_types": ["ats", "direct"]}, True),
    ({"deadline_within_days": 10}, False), ({"deadline_within_days": 30}, True),
    ({"deadline_within_days": 30, "_closed": True}, False),
    ({"companies_include": "beta, acme"}, True), ({"companies_exclude": "robot"}, False),
    ({"title_any": "data, backend"}, True), ({"title_any": "data"}, False),
    ({"exclude_words": "crypto"}, False), ({"exclude_words": "cryptography"}, True),
    ({"min_fit": 60}, False),
    ({"hide_applied": True}, False),
])
def test_plain_filters(pref, keep):
    item = ITEM | ({"deadline": "2026-11-30"} if pref.pop("_closed", False) else {})   # closed before TODAY
    assert filters.passes(item, filters.DEFAULTS | pref, applied={1}, fit=40, today=TODAY) is keep


def test_changing_filters_never_hits_the_search_rate_limit(api):
    client, st = api
    ids = engine.process(DemoProvider().items, st, True, TODAY)
    kws = expand.local_expand("machine learning")
    for i in range(10):                         # more than the search burst of 5
        assert client.put("/api/filters", json={"paid_only": i % 2 == 0}).status_code == 200
        r = client.post("/api/rerank", json={"ids": ids, "keywords": kws})
        assert r.status_code == 200 and set(r.json()) == {"candidate_ids", "from_query", "totals", "match", "needs_verification",
                                                          "rejected"}
    assert client.post("/api/rerank", json={"ids": ids, "keywords": []}).status_code == 422


def test_hide_no_deadline_and_posted_within():
    item = ITEM | {"deadline": None, "first_seen": "2020-01-01T00:00:00+00:00"}
    assert filters.passes(item, filters.DEFAULTS, today=TODAY)
    assert not filters.passes(item, filters.DEFAULTS | {"hide_no_deadline": True}, today=TODAY)
    # no posting date: not a failure but an unknown, so it goes to To verify instead of vanishing
    fails, unknown = filters.classify(item, filters.DEFAULTS | {"posted_within_days": 7}, today=TODAY)
    assert not fails and [u["detail"] for u in unknown] == ["Posting date not stated"]


def test_sort_options():
    st = Store(":memory:")
    ids = engine.process(DemoProvider().items, st, True, TODAY)
    kws = expand.local_expand("machine learning")
    by_pay = engine.rank(st, ids, kws, {"sort": "stipend"})["match"]
    pays = [i["pay_monthly_inr"] or -1 for i in by_pay]
    assert pays == sorted(pays, reverse=True) and len(by_pay) > 2
    by_dl = engine.rank(st, ids, kws, {"sort": "deadline"})["match"]
    dls = [i["deadline"] or "9999" for i in by_dl]
    today = date.today().isoformat()      # open deadlines first, then passed ones, then none stated
    assert dls == sorted(dls, key=lambda d: (d == "9999", d < today, d))


def test_filters_api_saves_rechecks_and_validates(api):
    client, st = api
    engine.process(DemoProvider().items, st, True, TODAY)
    g = client.get("/api/filters").json()
    assert g["active"] == 0 and g["filters"] == filters.DEFAULTS
    r = client.put("/api/filters", json={"paid_only": True, "work_mode": "remote"}).json()
    assert r["active"] == 2 and r["listings_rechecked"] == len(st.listing_ids())
    assert any(st.listing(i)["status"] == "rejected" for i in st.listing_ids())
    assert "original" not in g
    assert client.put("/api/filters", json={"preset": "original"}).status_code == 422
    r = client.put("/api/filters", json={"preset": "none"}).json()
    assert r["active"] == 0 and {st.listing(i)["status"] for i in st.listing_ids()} == {"match"}
    assert client.put("/api/filters", json={"work_mode": "moon"}).status_code == 422
    assert client.put("/api/filters", json={"min_fit": 101}).status_code == 422


def test_inbox_applies_plain_filters(api):
    client, st = api
    engine.process([{"title": "Backend Intern", "company": "Acme", "url": "https://a.example/1", "text": "x"},
                    {"title": "Data Intern", "company": "Beta", "url": "https://b.example/1", "text": "x"}], st, False)
    assert client.get("/api/listings").json()["total"] == 2
    client.put("/api/filters", json={"companies_exclude": "beta"})
    items = client.get("/api/listings").json()["items"]
    assert [i["company"] for i in items] == ["Acme"]
