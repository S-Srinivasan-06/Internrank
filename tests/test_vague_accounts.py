from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
import base64
import json

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, config, expand, llm, main, resume
from app.providers import DemoProvider
from app.query_catalog import QUERIES
from app.store import Store


@pytest.mark.parametrize("query", [
    "something in tech", "I like building things", "anything remote",
    "a decent-paying internship", "something with data near me",
    "whatever pays and doesn't need experience",
])
def test_vague_query_has_results_or_explainable_filter_groups(monkeypatch, demo_index, query):
    monkeypatch.setattr(main, "store", Store(":memory:"))
    response = TestClient(main.app).post("/api/search", json={"query": query, "use_llm": False})
    assert response.status_code == 200
    result = response.json()
    assert result["results"] or result["filtered_out"]          # something to show, or a count of what filters hid
    if query == "anything remote":
        assert result["browse"] and result["from_query"] == {"work_mode": "remote"}
        assert result["results"]
        assert all(job["work_mode"] == "remote" for job in result["results"])


def test_catalog_and_vague_filters():
    assert len(QUERIES) == len(set(QUERIES)) == 100
    assert expand.search_filters("data near me", {"country": "india"}) == {}
    assert expand.search_filters("a decent-paying internship", {}) == {"paid_only": True}


def test_account_writes_are_isolated_and_stale_replacements_conflict(monkeypatch):
    owners = {"alice": "11111111-1111-4111-8111-111111111111", "bob": "22222222-2222-4222-8222-222222222222"}
    rows = {}
    lock = Lock()

    def request(method, path, token=None, **kw):
        owner = owners[token]
        if path == "/auth/v1/user":
            return {"id": owner, "email_confirmed_at": "verified"}
        with lock:
            if method == "POST":
                if owner in rows:
                    raise HTTPException(409)
                assert kw["json"]["user_id"] == owner
                rows[owner] = kw["json"]
                return [rows[owner]]
            assert kw["params"]["user_id"] == f"eq.{owner}"
            row = rows.get(owner)
            if method == "GET":
                return [row.copy()] if row else []
            if not row or kw["params"]["revision"] != f"eq.{row['revision']}":
                return []
            rows[owner] = row | kw["json"]
            return [rows[owner]]

    monkeypatch.setattr(accounts, "_request", request)
    alice = accounts.AccountResume("Bearer alice")
    bob = accounts.AccountResume("Bearer bob")
    alice.replace({"text": "Alice"}, None)
    bob.replace({"text": "Bob"}, None)
    gate = Barrier(2)

    def replace(text):
        old = alice.read()
        gate.wait(timeout=5)
        try:
            alice.replace({"text": text}, old)
        except HTTPException as exc:
            return exc.status_code
        return 200

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(replace, ("first", "second"))) == [200, 409]
    assert bob.read()["profile"] == {"text": "Bob"}
    assert alice.read()["profile"]["text"] in {"first", "second"}


def test_vision_transcription_uses_image_bytes_and_does_not_cache(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "synthetic-key")
    requests = []

    def handle(req):
        requests.append(json.loads(req.content))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "test transcription"}]}}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        for raw in (b"first", b"second"):
            assert llm.generate("transcribe", image=("image/png", raw), client=client) == "test transcription"
    assert [base64.b64decode(r["contents"][0]["parts"][1]["inlineData"]["data"]) for r in requests] == [b"first", b"second"]
    monkeypatch.setattr(config, "RESUME_VISION_MODEL", "gemma-4-26b-a4b-it")
    monkeypatch.setattr(llm, "generate", lambda *a, **kw: (
        "Sample Candidate\nEducation\nBachelor of Computer Science 2028\nSkills\nPython and SQL\n"
        "Projects\nBuilt a searchable database for class assignments and a small API."
    ))
    profile = resume.parse_image(b"\x89PNG\r\n\x1a\n", "sample.png")
    assert "Python" in profile["all_skills"]
    assert profile["education"]["grad_year"] == 2028
    assert profile["extractor"] == "gemma-4-26b-a4b-it"


def test_hosted_resume_requires_account_and_keeps_account_data_out_of_shared_store(monkeypatch):
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.setattr(config, "ACCOUNTS", True)
    monkeypatch.setattr(main, "store", Store(":memory:"))
    profile = {
        "filename": "sample.pdf", "extractor": "pypdf", "split_words_fixed": [],
        "sections": {}, "contact": {}, "education": {}, "skills": [], "all_skills": [],
        "suggested_keywords": [], "text": "private synthetic text",
    }

    def request(method, path, token=None, **kw):
        assert token == "alice"
        if path == "/auth/v1/user":
            return {"id": "11111111-1111-4111-8111-111111111111", "email_confirmed_at": "verified"}
        if method == "GET":
            return []
        assert method == "POST"
        assert kw["json"]["profile"]["text"] == "private synthetic text"
        return [kw["json"]]

    monkeypatch.setattr(accounts, "_request", request)
    monkeypatch.setattr(resume, "parse", lambda *_: profile)
    with TestClient(main.app) as client:
        assert client.get("/api/resume").status_code == 401
        headers = {"Authorization": "Bearer alice", "X-Filename": "sample.pdf"}
        response = client.post("/api/resume", headers=headers, content=b"%PDF")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["uploaded"]
        assert "text" not in response.json()
        denied = client.post("/api/resume", headers=headers | {"X-Filename": "sample.png"}, content=b"png")
        assert denied.status_code == 422
        assert main.store.get_setting("resume") is None
        assert client.get("/api/applications").status_code == 404
