"""The AI assistant's search plan: only valid filters survive, and a busy model still searches the student's words."""
import json

from fastapi.testclient import TestClient

from app import assistant, llm, main


def fake_reply(monkeypatch, reply):
    monkeypatch.setattr(llm, "generate", lambda *a, **k: reply)


def test_plan_keeps_only_valid_filters_and_sorts(monkeypatch):
    fake_reply(monkeypatch, json.dumps({
        "reply": "Here are paid remote ML roles.", "search": True, "query": "machine learning intern",
        "filters": {"work_mode": ["remote"], "paid_only": True, "countries": ["IN"], "min_fit": 50,
                    "duration_months": "forever", "password": "x"},
        "sort": "stipend"}))
    p = assistant.plan([{"role": "user", "content": "paid remote ML in India"}], {}, None, main._valid_filter)
    assert p["query"] == "machine learning intern" and p["sort"] == "stipend" and p["search"]
    # min_fit needs a résumé; a nonsense duration and unknown keys are dropped
    assert p["filters"] == {"work_mode": ["remote"], "paid_only": True, "countries": ["IN"]}


def test_resume_only_options_are_kept_with_a_resume(monkeypatch):
    fake_reply(monkeypatch, '{"reply": "ok", "query": "backend intern", "filters": {"min_fit": 50}, "sort": "fit"}')
    profile = {"education": {"degree": "B.Tech", "grad_year": 2028}, "all_skills": ["Python", "FastAPI"]}
    p = assistant.plan([{"role": "user", "content": "jobs for me"}], {}, profile, main._valid_filter)
    assert p["filters"] == {"min_fit": 50} and p["sort"] == "fit"
    assert "Python" in assistant.resume_brief(profile) and "2028" in assistant.resume_brief(profile)


def test_busy_model_falls_back_to_the_words(monkeypatch):
    fake_reply(monkeypatch, None)
    p = assistant.plan([{"role": "user", "content": "data science intern"}], {}, None, main._valid_filter)
    assert p["fallback"] and p["query"] == "data science intern" and p["filters"] == {}


def test_hosted_assistant_needs_sign_in(monkeypatch):
    monkeypatch.setattr(main.config, "HOSTED", True)
    r = TestClient(main.app).post("/api/assistant", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 401
