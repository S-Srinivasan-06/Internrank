"""The job index (v2): parallel refresh, hybrid BM25 + embedding retrieval, grounded chat, cron auth."""
from datetime import date

import numpy as np
from fastapi.testclient import TestClient

from app import config, facts, filters, jobindex, llm, main
from app.store import Store


def lead(n, title, text="Python backend services.", source="Lever board: acme", **kw):
    return {"title": title, "company": "Acme", "url": f"https://jobs.lever.co/acme/{n}", "text": text,
            "source": source} | kw


def build(monkeypatch, tmp_path, sources, embed=None):
    monkeypatch.setattr(jobindex, "store", lambda: jobindex.LocalStore(tmp_path / "idx.db"))
    monkeypatch.setattr(jobindex, "INDEX", jobindex.Index())
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: sources)
    monkeypatch.setattr(llm, "embed", embed or (lambda texts, **kw: None))
    return jobindex.refresh(boards=[], embed_limit=100)


def test_internship_flag_comes_from_the_title_not_a_default(monkeypatch, tmp_path):
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [lead(1, "Backend Intern"), lead(2, "Account Executive")])])
    jobindex.INDEX.ensure()
    flags = {c["title"]: c["internship"] for c in jobindex.INDEX.cards}
    assert flags == {"Backend Intern": True, "Account Executive": False}


def test_parallel_refresh_reports_a_failed_source_and_does_not_mark_its_postings_gone(monkeypatch, tmp_path):
    good = [("Lever board: acme", lambda: [lead(1, "Backend Intern")]), ("Jobicy", lambda: [lead(9, "Data Intern", source="Jobicy")])]
    build(monkeypatch, tmp_path, good)
    def boom():
        raise RuntimeError("feed down")
    s = build(monkeypatch, tmp_path, [good[0], ("Jobicy", boom)])
    assert s["sources"]["Jobicy"] == {"ok": False, "error": "RuntimeError: feed down"}
    assert s["taken_down"] == 0                                    # a failed source says nothing about its postings
    s = build(monkeypatch, tmp_path, [good[0], ("Jobicy", lambda: [])])
    assert s["taken_down"] == 1                                    # it answered and the posting is gone


def test_hybrid_retrieval_fuses_bm25_and_meaning(monkeypatch, tmp_path):
    # fake 256-d embeddings: "agent" postings point one way, everything else another
    def vec(text):
        v = np.zeros(256, dtype=np.float32)
        v[0 if "agent" in text.lower() or "llm" in text.lower() else 1] = 1.0
        return list(v)
    fake = lambda texts, **kw: [vec(t) for t in texts]
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [
        lead(1, "LLM Platform Intern", "Build tools for language models."),       # meaning only (no 'agent')
        lead(2, "Agent Infrastructure Intern", "Agent runtime."),                 # words and meaning
        lead(3, "Marketing Intern", "Events and growth.")])], embed=fake)       # neither
    monkeypatch.setattr(jobindex, "query_vector", lambda q: vec(q))
    res = jobindex.search("agent intern", {}, use_llm=False)
    titles = [r["title"] for r in res["results"]]
    assert titles[0] == "Agent Infrastructure Intern" and "LLM Platform Intern" in titles
    assert "Marketing Intern" not in titles
    assert res["semantic"] is True and res["results"][0]["why"]["bm25_rank"] == 1


def test_filters_reject_and_type_check(monkeypatch, tmp_path):
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [
        lead(1, "Backend Intern", "Unpaid internship. Remote, open worldwide."), lead(2, "Data Intern", "Stipend ₹50,000 per month.")])])
    res = jobindex.search("intern", {"paid_only": True}, use_llm=False)     # nothing to match on: browse, filtered
    assert [r["title"] for r in res["results"]] == ["Data Intern"] and res["filtered_out"] == 1
    assert filters.merge({"min_fit": "x", "paid_only": "yes", "work_mode": ["mars"], "sort": "newest"}) == \
        filters.DEFAULTS | {"sort": "newest"}                       # wrong types dropped, never a crash


def test_chat_answers_only_from_retrieved_postings(monkeypatch, tmp_path):
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [lead(1, "Backend Intern"), lead(2, "Data Intern")])])
    monkeypatch.setattr(llm, "generate", lambda prompt, **kw: "Try the backend role [1]. Also see [7].")
    out = jobindex.chat([{"role": "user", "content": "backend intern?"}], {})
    assert [c["n"] for c in out["citations"]] == [1] and "[7]" not in out["answer"]   # invented citation removed
    assert out["citations"][0]["id"] == out["jobs"][0]["id"] and out["fallback"] is False
    monkeypatch.setattr(llm, "generate", lambda prompt, **kw: None)                      # model busy
    out = jobindex.chat([{"role": "user", "content": "backend intern?"}], {})
    assert out["fallback"] and out["jobs"] and "unavailable" in out["answer"]


def test_chat_and_job_endpoints(monkeypatch, tmp_path):
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [lead(1, "Backend Intern")])])
    monkeypatch.setattr(main, "store", Store(":memory:"))
    monkeypatch.setattr(llm, "generate", lambda prompt, **kw: "One fits [1].")
    c = TestClient(main.app)
    out = c.post("/api/chat", json={"messages": [{"role": "user", "content": "backend"}]}).json()
    jid = out["citations"][0]["id"]
    j = c.get(f"/api/job/{jid}").json()
    assert j["title"] == "Backend Intern" and j["text"] == "Python backend services." and j["checks"]
    assert c.get("/api/job/nope").status_code == 404


def test_cron_refresh_needs_the_secret(monkeypatch, tmp_path):
    monkeypatch.setenv("CRON_SECRET", "s3cret-test")
    called = []
    monkeypatch.setattr(jobindex, "refresh", lambda **kw: called.append(kw) or {"postings": 0})
    c = TestClient(main.app)
    assert c.post("/api/cron/refresh").status_code == 401
    assert c.post("/api/cron/refresh", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.post("/api/cron/refresh", headers={"Authorization": "Bearer s3cret-test"}).json() == {"postings": 0}
    monkeypatch.setenv("CRON_SECRET", "")
    assert c.post("/api/cron/refresh", headers={"Authorization": "Bearer "}).status_code == 401   # unset = closed


def test_pay_period_stated_elsewhere_in_the_posting():
    text = "This role has the hourly base pay rate stated below.\n$46 — $46 USD\nBenefits."
    p = facts.extract("Data Engineer Intern", text, date(2026, 12, 5))["pay"]
    assert p["status"] == "known" and p["monthly_inr"] == round(46 * facts.MONTH_HOURS * config.INR_PER["USD"])
    both = "Hourly or annual depending on location. $46 — $46 USD"
    assert facts.extract("Intern", both, date(2026, 12, 5))["pay"]["status"] == "unclear_period"   # ambiguous stays unclear

def test_european_thousands_and_no_guessing_from_salary_range():
    text = "We are sharing the base salary range for this position.\nLocation based applicants \u20ac5.000 \u2014 \u20ac6.250 EUR\nGenerous annual leave."
    p = facts.extract("Machine Learning Intern", text, date(2026, 12, 5))["pay"]
    assert p["status"] == "unclear_period" and p["min"] == 5000          # not \u20ac5, and not guessed as yearly


def test_quantum_is_not_quant():
    from app import expand
    kws = expand.local_expand("quantum physics")
    assert not any("quantitative" in k or k.startswith("quant intern") for k in kws) and "physics intern" in kws
    assert "quantitative research intern" in expand.local_expand("quant intern")
    assert not expand.text_has("quantum computing lab", ["quant"]) and expand.text_has("a quant desk", ["quant"])


def test_stemmer_lookalikes_are_not_matches(monkeypatch, tmp_path):
    build(monkeypatch, tmp_path, [("Lever board: acme", lambda: [
        lead(1, "Mechanical Design Co-Op", "Physical prototyping of hardware."),     # "physical" is not "physics"
        lead(2, "Research Intern", "We study quantum error correction and physics.")])])
    res = jobindex.search("quantum physics", {}, use_llm=False)
    assert [r["title"] for r in res["results"]] == ["Research Intern"]


def test_summer_start_year_is_general():
    from app import rules
    assert facts.year_options(date(2026, 12, 5)) == [2026, 2027, 2028, 2029]
    assert facts.year_options(date(2030, 1, 1)) == [2030, 2031, 2032, 2033]
    assert facts.next_summer(date(2026, 12, 5)) == 2027 and facts.next_summer(date(2028, 3, 1)) == 2028
    f = facts.extract("2028 Summer Intern", "On-site in Pune, India. Stipend ₹60,000 per month.", date(2026, 12, 5))
    assert f["start"]["summer_years"] == [2028]
    def check(year):
        ev = rules.evaluate(f, prefs=filters.DEFAULTS | {"summer_year": year})
        return [c for c in ev["checks"] if c["rule"] == "Summer start"][0]["result"], ev["status"]
    assert check(2028) == ("pass", "match") and check(2027) == ("fail", "rejected")
    assert filters.merge({"summer_2027": True})["summer_year"] == facts.next_summer()      # old saved preference


def test_a_rolling_feed_dropping_a_posting_does_not_mark_it_taken_down(monkeypatch, tmp_path):
    item = lead(5, "Data Intern", source="Arbeitnow")
    build(monkeypatch, tmp_path, [("Arbeitnow", lambda: [item])])
    assert build(monkeypatch, tmp_path, [("Arbeitnow", lambda: [])])["taken_down"] == 0      # just scrolled off
    st = jobindex.store()
    st.db.execute("UPDATE job_index SET first_seen='2020-01-01T00:00:00+00:00'"); st.db.commit()
    assert build(monkeypatch, tmp_path, [("Arbeitnow", lambda: [])])["taken_down"] == 1      # old by now



def test_application_windows_and_original_pay():
    today = date(2026, 12, 5)
    future = {"facts": {"opens_at": "2026-12-06", "reference_lead": True}}
    unknown = {"facts": {"reference_lead": True}}
    closed = {"facts": {"opening": {"open": False}}}
    assert jobindex.in_window(future, "future", today)
    assert not jobindex.in_window(future, "live", today)
    assert jobindex.in_window(unknown, None, today)
    assert not jobindex.in_window(unknown, "live", today)
    assert jobindex.in_window(closed, "closed", today)
    assert jobindex.in_window({"deadline": "2026-12-05"}, "live", today)
    assert jobindex.posting_pay({"pay_text": "USD 42/hour", "pay_monthly_inr": 500000}) == "USD 42/hour"
