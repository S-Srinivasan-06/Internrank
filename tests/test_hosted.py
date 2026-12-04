import pytest
from fastapi.testclient import TestClient

from app import config, main
from app.providers import DemoProvider
from app.store import Store


@pytest.fixture
def hosted(monkeypatch):
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(main, "store", Store(":memory:"))
    monkeypatch.setattr(main, "get_provider", DemoProvider)
    with TestClient(main.app) as client:
        yield client


def test_hosted_search_filters_and_discards_search_records(hosted, demo_index):
    assert hosted.get("/").status_code == 200
    assert hosted.get("/healthz").json() == {"status": "ok", "database": "ok"}
    assert hosted.get("/api/status").json()["hosted"] is True
    assert hosted.get("/api/filters").json()["filters"]["work_mode"] == "any"
    res = hosted.post("/api/search", json={"query": "remote sde", "use_llm": False}).json()
    assert res["from_query"] == {"work_mode": "remote"}
    assert all(row["work_mode"] == "remote" for row in res["results"])
    assert not main.store.listing_ids()                        # searches read the index, never the shared store
    second = hosted.post("/api/search", json={"query": "remote sde", "ignore_intent": True,
                                              "keywords": res["keywords"]}).json()
    assert second["from_query"] == {}
    assert second["total"] >= res["total"] and any(row["url"].startswith("https://") for row in second["results"])
    job = hosted.get(f"/api/job/{second['results'][0]['id']}").json()     # job pages work on the hosted site now
    assert job["checks"] and job["text"]
    assert not main.store.listing_ids()


@pytest.mark.parametrize("method,path", [
    ("POST", "/api/resume"), ("GET", "/api/resume"), ("GET", "/api/ingest/schema"),
    ("GET", "/api/applications"), ("PUT", "/api/settings"), ("PUT", "/api/filters"),
    ("POST", "/api/saved"), ("POST", "/api/expand"), ("GET", "/docs"), ("GET", "/openapi.json"),
])
def test_hosted_routes_exclude_local_features(hosted, method, path):
    resp = hosted.request(method, path, headers={"content-type": "application/json"}, content=b"{}")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Use the local app for this feature."



def test_unverified_reference_list_never_appears_as_live_results(hosted, demo_index):
    """The hard-coded reference list (unverified, frozen dates) is no longer mixed into search results."""
    from app.reference_jobs import ReferenceJobs

    from app import providers
    from app.discovery import free_providers
    # neither the live provider nor the index's public feeds include the unverified reference list
    assert not any(isinstance(p, ReferenceJobs) for p in providers.live_provider([]).parts)
    assert not any(isinstance(feed, ReferenceJobs) for feed in free_providers())
    # and search pages don't overlap
    first = hosted.post("/api/search", json={"query": "intern", "use_llm": False}).json()
    second = hosted.post("/api/search", json={"query": "intern", "use_llm": False, "page": 2}).json()
    assert first["page_size"] == 25 and first["total"] > 0
    assert {row["id"] for row in first["results"]}.isdisjoint({row["id"] for row in second["results"]})
    assert not main.store.listing_ids()


def test_semantic_ranking_uses_posting_text_and_rejects_unknown_ids(monkeypatch):
    from app import semantic

    result = {"match": [{"id": 1, "title": "Office coordinator", "text": "Occasional Python use"},
                        {"id": 2, "title": "Backend engineer", "text": "Build Python APIs"}],
              "needs_verification": [], "rejected": [{"id": 3}]}
    monkeypatch.setattr(semantic.llm, "enabled", lambda: True)

    def model(prompt, **kwargs):
        assert "Build Python APIs" in prompt
        return [2]

    monkeypatch.setattr(semantic.llm, "generate_json", model)
    assert semantic.rerank("Python backend", result)
    assert [item["id"] for item in result["match"]] == [2, 1]
    monkeypatch.setattr(semantic.llm, "generate_json", lambda *args, **kwargs: [3])
    assert not semantic.rerank("Python backend", result)



def test_speech_intent_survives_a_model_that_suggests_only_general_ml(monkeypatch):
    from app import expand, semantic

    assert "speech recognition" in expand.search_terms("speech recognition internship", ["machine learning"])
    result = {"match": [{"id": 1, "title": "Machine Learning Intern", "text": ""},
                        {"id": 2, "title": "Speech AI/ML Engineer Internship", "text": ""}],
              "needs_verification": []}
    monkeypatch.setattr(semantic.llm, "enabled", lambda: True)
    monkeypatch.setattr(semantic.llm, "generate_json", lambda *args, **kwargs: [1, 2])
    assert semantic.rerank("speech recognition internship", result)
    assert [item["id"] for item in result["match"]] == [2, 1]
