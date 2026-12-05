import json
from datetime import date, datetime

import httpx
import pytest

from eval.eligibility_fixture import BENCHMARK_FILTERS
from app import config, engine, expand, facts, filters, rules, scheduler
from app.canon import canonical_url
from app.providers import BraveProvider, DemoProvider
from app.store import Store

TODAY = date(2026, 12, 4)
FIX = {f["id"]: f for f in json.load(open("app/fixtures/listings.json", encoding="utf-8"))}


def status_of(fid):
    f = FIX[fid]
    return rules.evaluate(facts.extract(f["title"], f["text"], TODAY), prefs=BENCHMARK_FILTERS)


def fails(fid):
    return [c["rule"] for c in status_of(fid)["checks"] if c["result"] == "fail"]


def ruled(st: Store) -> Store:
    """These tests check the rule outcomes, so they turn on the 'original rules' filter preset."""
    st.set_setting("filters", BENCHMARK_FILTERS)
    return st


@pytest.fixture
def store():
    return ruled(Store(":memory:"))


# ---------- duplicates
def test_canonical_url_strips_tracking_fragment_and_slash():
    a = "https://www.insiderone.in/jobs/x/?utm_source=newsletter&utm_campaign=dec#apply"
    assert canonical_url(a) == canonical_url("https://insiderone.in/jobs/x")


def test_fixture_duplicates_collapse_and_direct_source_wins(store):
    ids = engine.process(DemoProvider().items, store, demo=True, today=TODAY)
    rows = [store.listing(i) for i in ids]
    small = [r for r in rows if r["title"].startswith("AI and Machine Learning Intern (Small Models)")]
    llm = [r for r in rows if r["title"] == "LLM Application Developer Intern"]
    assert len(small) == 1 and small[0]["source_type"] != "aggregator"   # LinkedIn repost dropped
    assert len(llm) == 1                                                 # utm + fragment variant merged
    assert len(ids) == len(FIX) - 2


def test_same_listing_twice_is_one_row(store):
    leads = [FIX["f02"], dict(FIX["f02"], url=FIX["f02"]["url"] + "?utm_source=x")]
    assert len(engine.process(leads, store, True, TODAY)) == 1


# ---------- pay
def test_below_floor_rejected():
    assert "Stipend" in fails("f10")                      # ₹15,000 engineering


def test_unknown_pay_needs_verification():
    assert status_of("f17")["status"] == "needs_verification"   # "competitive stipend"


def test_up_to_range_is_not_guaranteed_pay():
    ev = status_of("f01")                                  # Elip: "up to ₹75,000"
    assert ev["status"] == "needs_verification"
    assert [c for c in ev["checks"] if c["rule"] == "Stipend"][0]["result"] == "unknown"


def test_up_to_ceiling_below_floor_is_rejected():
    assert "Stipend" in fails("f29")                      # up to ₹30,000 < ₹40,000


def test_research_floor_differs_from_engineering():
    assert status_of("f11")["status"] == "match"          # research ₹25,000 >= ₹20,000
    assert "Stipend" in fails("f12")                      # engineering ₹25,000 < ₹40,000


def test_range_uses_lower_bound_and_unit_conversions():
    assert facts.parse_pay("Stipend ₹40,000 - ₹60,000 per month")["monthly_inr"] == 40_000
    assert facts.parse_pay("Stipend 6 LPA")["monthly_inr"] == 50_000
    assert facts.parse_pay("Pay $30 per hour")["monthly_inr"] == 30 * 160 * 85
    eth = facts.parse_pay("Stipend CHF 4,000 total for the two-month programme")
    assert eth["monthly_inr"] == 2_000 * 97


def test_unpaid_and_on_campus_and_closed_rejected():
    assert "Paid" in fails("f09")
    assert "Off-campus" in fails("f25")
    assert "Open" in fails("f20")


# ---------- India eligibility, timing, visa
def test_remote_us_only_rejected():
    assert "Work from India" in fails("f08")


def test_remote_eu_only_rejected_and_unknown_country_verified():
    assert "Work from India" in fails("f22")
    assert status_of("f27")["status"] == "needs_verification"


def test_remote_worldwide_passes():
    assert status_of("f21")["status"] == "match"


def test_in_person_must_be_summer_2027():
    assert "Summer start" in fails("f13")                  # Bengaluru, starts Jan 2027
    assert status_of("f14")["status"] == "match"          # Bengaluru, summer 2027


def test_overseas_needs_visa_support():
    assert "Visa / work permit" in fails("f15")           # London, unable to sponsor
    assert status_of("f16")["status"] == "needs_verification"   # Singapore, visa not stated
    assert status_of("f07")["status"] == "match"          # ETH: visa costs covered, Jul-Aug 2027


# ---------- relevance never overrides a deal-breaker
def test_perfect_keyword_match_us_only_is_never_ranked(store):
    kws = expand.local_expand("AI agent intern")
    ids = engine.process(DemoProvider().items, store, True, TODAY)
    us = next(i for i in ids if store.listing(i)["title"].startswith("AI Agent Engineering Intern"))
    raw = store.bm25(ids, expand.fts_query(kws))
    assert raw[us] == min(raw.values())                   # best keyword score of every listing...
    res = engine.rank(store, ids, kws)
    ranked = [i["id"] for i in res["match"] + res["needs_verification"]]
    assert us not in ranked                               # ...and still rejected
    assert us in [i["id"] for i in res["rejected"]]


def test_user_filters_only_narrow(store):
    ids = engine.process(DemoProvider().items, store, True, TODAY)
    kws = expand.local_expand("computer vision")
    every = engine.rank(store, ids, kws)
    remote = engine.rank(store, ids, kws, {"work_mode": "remote"})
    assert {i["id"] for i in remote["match"]} <= {i["id"] for i in every["match"]}
    assert all(i["facts"]["location"]["mode"] == "remote" for i in remote["match"])


# ---------- saved searches and schedule
def test_repeated_runs_do_not_flag_same_jobs_as_new(store):
    sid = store.add_saved("agents", "AI agent intern", expand.local_expand("AI agent intern"), {}, "14:00")
    first = engine.run_saved(store, DemoProvider(), sid, "manual", TODAY)
    second = engine.run_saved(store, DemoProvider(), sid, "schedule", TODAY)
    assert first["ok"] and len(first["new_ids"]) == first["matches"] + first["needs_verification"] > 0
    assert second["ok"] and second["new_ids"] == []
    assert store.saved(sid)["last_new"] == 0


def test_schedule_runs_once_per_day_after_2pm_ist(store):
    sid = store.add_saved("agents", "AI agent intern", ["AI agent intern"], {}, "14:00")
    fac = lambda: DemoProvider()
    assert scheduler.tick(store, fac, datetime(2026, 12, 4, 13, 59, tzinfo=engine.IST)) == []
    assert scheduler.tick(store, fac, datetime(2026, 12, 4, 14, 0, tzinfo=engine.IST)) == [sid]
    assert scheduler.tick(store, fac, datetime(2026, 12, 4, 18, 0, tzinfo=engine.IST)) == []
    assert scheduler.tick(store, fac, datetime(2026, 12, 5, 14, 1, tzinfo=engine.IST)) == [sid]
    runs = store.runs(sid)
    assert [r["trigger"] for r in runs] == ["schedule", "schedule"]
    assert runs[0]["new_ids"] == []                       # day 2 found nothing new


def test_run_error_is_recorded_not_raised(store):
    class Broken:
        name = "brave"
        def search(self, kws): raise RuntimeError("Brave returned 429")
    sid = store.add_saved("x", "x", ["x"], {}, "14:00")
    r = engine.run_saved(store, Broken(), sid, "manual", TODAY)
    assert not r["ok"] and store.saved(sid)["last_status"] == "error" and "429" in store.saved(sid)["last_error"]


# ---------- expansion: at most one optional LLM call, local fallback
def test_expansion_without_key_uses_synonym_map(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    out = expand.expand("AI agent intern")
    assert out["source"] == "synonym_map"
    assert {"LLM intern", "LangGraph intern", "AI engineer intern"} <= set(out["keywords"])


def test_expansion_llm_one_call_and_fallback(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    calls = []

    def ok(req):
        calls.append(req)
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(["LLM intern", "LangGraph intern"])}]}}]}
        return httpx.Response(200, json=body)
    out = expand.expand("AI agent intern", client=httpx.Client(transport=httpx.MockTransport(ok)))
    assert out["source"] == "llm" and out["keywords"][0] == "AI agent intern" and len(calls) == 1
    assert calls[0].headers["x-goog-api-key"] == "test-key" and "key=" not in str(calls[0].url)   # never in the URL
    # the same search again is answered from memory: no second call
    assert expand.expand("AI agent intern", client=httpx.Client(transport=httpx.MockTransport(ok)))["source"] == "llm"
    assert len(calls) == 1

    def boom(req):
        calls.append(req)
        return httpx.Response(500)
    from app import llm
    llm.reset()
    out = expand.expand("AI agent intern", client=httpx.Client(transport=httpx.MockTransport(boom)))
    # one retry on 500, then the same prompt to the backup Gemma model (also one retry), then the local rules
    assert out["source"] == "synonym_map" and len(calls) == 5
    assert config.GEMINI_BACKUP_MODEL in str(calls[3].url) and config.GEMINI_BACKUP_MODEL in str(calls[4].url)


# ---------- Brave provider (mocked HTTP; the live API is not reachable from CI)
def test_brave_provider_parses_results():
    seen = {}

    def handler(req):
        seen["token"] = req.headers.get("X-Subscription-Token")
        return httpx.Response(200, json={"web": {"results": [
            {"title": "<strong>LLM</strong> Intern", "url": "https://jobs.lever.co/acme/1?utm_source=x",
             "description": "Remote, open to candidates anywhere in India. Stipend ₹50,000 per month.",
             "profile": {"name": "Acme"}}]}})
    p = BraveProvider("k", httpx.Client(transport=httpx.MockTransport(handler)))
    leads = p.search(["LLM intern"])
    assert seen["token"] == "k" and leads[0]["title"] == "LLM Intern" and leads[0]["company"] == "Acme"
    s = ruled(Store(":memory:"))
    ids = engine.process(leads, s, False, TODAY)
    # snippet says nothing about a deadline: a lead, so it needs verification rather than a match
    assert s.listing(ids[0])["status"] == "needs_verification"
