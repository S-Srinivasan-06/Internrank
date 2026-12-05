"""Shared query cache, search-time re-check, two-strike removal, duration sort and paced embedding."""
import httpx
import numpy as np
import pytest

from app import expand, facts, jobindex, llm


def lead(n, title, text="Python backend services.", source="Lever board: acme", url=None):
    return {"title": title, "company": "Acme", "url": url or f"https://jobs.lever.co/acme/{n}", "text": text,
            "source": source}


def unit(*hot):
    v = np.zeros(256, dtype=np.float32)
    for i, w in hot:
        v[i] = w
    return list(v / np.linalg.norm(v))


@pytest.fixture
def idx(monkeypatch, tmp_path):
    """A small index; the model and the embedding API are counted fakes."""
    calls = {"understand": 0, "embed_query": 0}
    vectors = {"backend intern": unit((0, 1)), "backend internship roles": unit((0, 1), (5, 0.25)),
               "frontend intern": unit((0, 1), (6, 0.45))}

    def embed(texts, query=False, **kw):
        if query:
            calls["embed_query"] += 1
            return [vectors.get(t, unit((9, 1))) for t in texts]
        return [unit((0, 1)) if "backend" in t.lower() else unit((3, 1)) for t in texts]

    def understand(query, client=None):
        calls["understand"] += 1
        return {"keywords": ["backend intern", "server side intern"], "filters": {}}
    monkeypatch.setattr(jobindex, "store", lambda: jobindex.LocalStore(tmp_path / "idx.db"))
    monkeypatch.setattr(jobindex, "INDEX", jobindex.Index())
    monkeypatch.setattr(llm, "embed", embed)
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(expand, "llm_understand", understand)
    for name, empty in (("_qcache", {}), ("_mem", {}), ("_hidden", set())):
        monkeypatch.setattr(jobindex, name, empty)
    monkeypatch.setattr(jobindex, "_recent", {"at": 0.0, "keys": [], "queries": [], "matrix": None})
    def refresh(items):
        monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("Lever board: acme", lambda: items),
                                                                          ("Remotive", lambda: [])])
        return jobindex.refresh(boards=[], embed_limit=100)
    refresh([lead(1, "Backend Intern", "Backend APIs. A 12-week internship."), lead(2, "Marketing Intern", "Events."),
             lead(3, "Backend Engineering Intern", "Six month co-op on APIs.")])
    return calls, refresh


def test_cache_key_ignores_order_case_and_plurals():
    assert jobindex.cache_key("Remote ML Internships", False) == jobindex.cache_key("ml intern remote", False)
    assert jobindex.cache_key("ml jobs", True) != jobindex.cache_key("ml jobs", False)


def test_a_repeat_search_skips_the_model_and_the_embedding(idx):
    calls, _ = idx
    first = jobindex.search("backend intern", {})
    assert calls == {"understand": 1, "embed_query": 1} and first["cache"] == "new"
    jobindex._mem.clear()                                   # another server instance: read from the database
    jobindex._qcache.clear()
    again = jobindex.search("Backend Interns", {})          # same search, other spelling
    assert calls == {"understand": 1, "embed_query": 1} and again["cache"] == "exact"
    assert [r["id"] for r in again["results"]] == [r["id"] for r in first["results"]]
    row = jobindex.store().cache_get(jobindex.cache_key("backend intern", False))
    assert row["understanding"]["source"] == "llm" and row["embedding"] and len(row["job_ids"]) == 2


def test_a_search_meaning_the_same_borrows_the_reading_but_not_a_close_neighbour(idx):
    calls, _ = idx
    jobindex.search("backend intern", {})
    same = jobindex.search("backend internship roles", {})  # cosine ~0.97 with "backend intern"
    assert same["cache"] == "similar" and same["similar_to"] == "backend intern"
    assert "server side intern" in same["keywords"]          # the model's keywords, reused
    jobindex._recent["at"] = 0.0
    near = jobindex.search("frontend intern", {})            # cosine ~0.91: a different search
    assert near["cache"] == "new" and not near.get("similar_to")


def test_cache_table_missing_never_fails_a_search(monkeypatch):
    st = jobindex.SupabaseStore.__new__(jobindex.SupabaseStore)
    def missing(*a, **kw):
        raise RuntimeError("Supabase query_cache: HTTP 404")
    st._req = missing
    monkeypatch.setattr(jobindex, "_cache_off", {"until": 0.0})
    assert st.cache_get("x") is None and st.cache_recent() == [] and st.cache_put({"key": "x"}) is None
    assert jobindex._cache_off["until"] > 0                  # and it stops trying for a while


def test_a_cached_search_older_than_12_hours_rechecks_feed_postings(idx, monkeypatch):
    calls, refresh = idx
    feed = [lead(7, "Backend Intern at Feedco", "Backend APIs.", source="Remotive", url="https://remotive.com/j/7"),
            lead(8, "Backend Intern at Blockedco", "Backend APIs.", source="Remotive", url="https://remotive.com/j/8")]
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("Remotive", lambda: feed)])
    jobindex.refresh(boards=[], embed_limit=100)
    status = {"https://remotive.com/j/7": 404, "https://remotive.com/j/8": 403}
    monkeypatch.setattr(jobindex.httpx, "get", lambda url, **kw: httpx.Response(status[url]))
    monkeypatch.setattr("app.company.is_public_host", lambda h: True)
    jobindex.search("backend intern", {})
    st = jobindex.store()
    st.db.execute("UPDATE query_cache SET checked_at='2020-01-01T00:00:00+00:00'"); st.db.commit()
    jobindex._mem.clear()
    out = jobindex.search("backend intern", {})
    titles = [r["title"] for r in out["results"]]
    assert out["rechecked_gone"] == 1 and "Backend Intern at Feedco" not in titles      # 404: gone
    assert "Backend Intern at Blockedco" in titles                                     # 403 says nothing
    gone = dict(st.db.execute("SELECT id, gone_at FROM job_index").fetchall())
    assert gone[jobindex.job_id("https://remotive.com/j/7")] and not gone[jobindex.job_id("https://remotive.com/j/8")]


def test_two_strikes_before_a_posting_is_deleted(idx):
    _, refresh = idx
    keep = [lead(1, "Backend Intern", "Backend APIs. A 12-week internship."), lead(2, "Marketing Intern", "Events.")]
    assert refresh(keep)["taken_down"] == 1                  # first miss: hidden, kept
    st = jobindex.store()
    assert st.db.execute("SELECT count(*) FROM job_index").fetchone()[0] == 3
    assert refresh(keep)["deleted"] == 0                     # missed again too soon: still kept
    st.db.execute("UPDATE job_index SET gone_at='2020-01-01T00:00:00+00:00' WHERE gone_at IS NOT NULL"); st.db.commit()
    assert refresh(keep)["deleted"] == 1                     # missed again 5+ hours later: deleted
    assert st.db.execute("SELECT count(*) FROM job_index").fetchone()[0] == 2


def test_duration_is_read_and_sorts_shortest_first(idx):
    assert facts.parse_duration("This 12-week internship")["months"] == 2.8
    assert facts.parse_duration("2+ years of experience required")["months"] is None
    out = jobindex.search("backend intern", {"sort": "duration"}, use_llm=False)
    assert [(r["title"], r["duration_months"]) for r in out["results"]] == [
        ("Backend Intern", 2.8), ("Backend Engineering Intern", 6)]


def test_paced_embedding_step(idx, monkeypatch):
    st = jobindex.store()
    st.db.execute("UPDATE job_index SET embedding=NULL"); st.db.commit()
    out = jobindex.embed_some(2)
    assert out == {"embedded_now": 2, "awaiting_embedding": 1, "embed_error": None}
    assert jobindex.embed_some(5)["awaiting_embedding"] == 0


def test_a_rolling_feed_posting_is_not_deleted_while_young(idx, monkeypatch):
    item = lead(9, "Data Intern", source="Arbeitnow", url="https://arbeitnow.com/j/9")
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("Arbeitnow", lambda: [item])])
    jobindex.refresh(boards=[], embed_limit=0)
    st = jobindex.store()
    st.db.execute("UPDATE job_index SET gone_at='2020-01-01T00:00:00+00:00' WHERE id=?", (jobindex.job_id(item["url"]),))
    st.db.commit()
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("Arbeitnow", lambda: [])])
    assert jobindex.refresh(boards=[], embed_limit=0)["deleted"] == 0       # scrolled off a "newest 300" feed


def test_a_rules_reading_retries_the_model_at_most_every_30_minutes(idx, monkeypatch):
    calls, _ = idx
    monkeypatch.setattr(expand, "llm_understand", lambda q, client=None: calls.__setitem__("understand", calls["understand"] + 1))
    jobindex.search("backend intern", {})                     # model busy: read by the rules, cached with the vector
    assert calls["understand"] == 1
    jobindex.search("backend intern", {})                     # just tried: no second model call
    assert calls["understand"] == 1


def test_a_signed_out_search_neither_blocks_nor_overwrites_the_models_reading(idx):
    calls, _ = idx
    jobindex.search("backend intern", {}, use_llm=False)          # signed out: read by the rules
    assert calls["understand"] == 0
    jobindex.search("backend intern", {}, use_llm=True)           # signed in right after: the model is asked at once
    assert calls["understand"] == 1
    st, key = jobindex.store(), jobindex.cache_key("backend intern", False)
    assert st.cache_get(key)["understanding"]["source"] == "llm"
    st.db.execute("UPDATE query_cache SET checked_at='2020-01-01T00:00:00+00:00'"); st.db.commit()
    jobindex._mem.clear()
    jobindex.search("backend intern", {}, use_llm=False)          # signed out, 12 h later: re-check rewrites the row
    assert st.cache_get(key)["understanding"]["source"] == "llm"
