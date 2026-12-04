import httpx
from fastapi.testclient import TestClient

from app import accounts, analytics, config, main, net
from app.providers import DemoProvider
from app.store import Store

OWNER = "11111111-1111-4111-8111-111111111111"
VISITOR = "22222222-2222-4222-8222-222222222222"


def enable_admin(monkeypatch):
    monkeypatch.setattr(config, "ACCOUNTS", True)
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.setattr(config, "ADMIN_USER_IDS", {OWNER})
    monkeypatch.setattr(config, "SUPABASE_ANALYTICS_SECRET_KEY", "sb_secret_test_placeholder")


def test_admin_requires_verified_allowlisted_supabase_account(monkeypatch):
    enable_admin(monkeypatch)
    monkeypatch.setattr(accounts, "_request", lambda method, path, token, **kwargs: {
        "id": OWNER if token == "admin" else VISITOR, "email_confirmed_at": "verified", "user_metadata": {"role": "admin"}
    })
    monkeypatch.setattr(analytics, "daily", lambda days: [{"day": "2026-12-04", "searches": 3}])
    client = TestClient(main.app)
    assert client.get("/admin").status_code == 200
    assert client.get("/api/admin/analytics").status_code == 401
    assert client.get("/api/admin/analytics", headers={"Authorization": "Bearer visitor"}).status_code == 403
    response = client.get("/api/admin/analytics?days=30", headers={"Authorization": "Bearer admin"})
    assert response.status_code == 200
    assert response.json()["daily"][0]["searches"] == 3
    assert response.headers["cache-control"] == "no-store"
    assert "sb_secret_" not in response.text


def test_search_records_only_aggregate_fields_and_survives_reporting_failure(monkeypatch, demo_index):
    import time
    enable_admin(monkeypatch)
    monkeypatch.setattr(main, "store", Store(":memory:"))
    calls = []

    def record(method, path, **kwargs):
        calls.append((path, kwargs["json"]))
        raise httpx.ConnectError("synthetic outage")

    monkeypatch.setattr(analytics, "_request", record)
    result = TestClient(main.app).post("/api/search", json={"query": "anything remote", "use_llm": False})
    assert result.status_code == 200                              # the outage never reaches the user
    for _ in range(50):                                           # recorded in the background, off the request path
        if calls:
            break
        time.sleep(0.02)
    path, event = calls[0]
    assert path == "rpc/record_search_analytics"
    assert event["browsed"] and not event["empty_result"]
    assert set(event) == {"expansion_source", "failed", "empty_result", "browsed", "source_warning", "duration_ms"}


def test_scrape_token_and_metric_exposition(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(config, "METRICS_TOKEN", "")
    assert client.get("/metrics").status_code == 404
    monkeypatch.setattr(config, "METRICS_TOKEN", "metrics-only")
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    client.get("/healthz")
    net.stats("fixture").http_503 = 2
    data = client.get("/metrics", headers={"Authorization": "Bearer metrics-only"})
    assert data.status_code == 200
    assert 'internrank_http_requests_total{route="GET /healthz"}' in data.text
    assert 'internrank_source_http_503_total{source="fixture"} 2' in data.text
    assert "metrics-only" not in data.text



def test_signup_and_login_use_separate_limits(monkeypatch):
    enable_admin(monkeypatch)
    client = TestClient(main.app)
    monkeypatch.setattr(accounts, "signup", lambda email, password: {"message": "Check your inbox."})
    monkeypatch.setattr(accounts, "login", lambda email, password: {"access_token": "test"})
    body = {"email": "person@example.test", "password": "Abc123!x"}
    assert client.post("/api/account/signup", json=body).status_code == 202
    assert client.post("/api/account/signup", json=body).status_code == 202
    limited = client.post("/api/account/signup", json=body)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    assert client.post("/api/account/login", json=body).status_code == 200


def test_unverified_account_cannot_get_a_session(monkeypatch):
    enable_admin(monkeypatch)
    monkeypatch.setattr(accounts, "_request", lambda *a, **kw: {
        "access_token": "unverified-test-token", "user": {"id": OWNER, "email_confirmed_at": None}
    })
    result = TestClient(main.app).post("/api/account/login", json={
        "email": "person@example.test", "password": "long-test-password"
    })
    assert result.status_code == 401
    assert "unverified-test-token" not in result.text


def test_database_admin_membership_and_alias(monkeypatch):
    enable_admin(monkeypatch)
    monkeypatch.setattr(config, "ADMIN_USER_IDS", set())
    monkeypatch.setattr(config, "ADMIN_LOGIN_EMAIL", "owner@example.test")
    def request(method, path, token=None, **kw):
        if path.endswith("/token"):
            assert kw["json"]["email"] == "owner@example.test"
            return {"access_token": "owner", "user": {"email_confirmed_at": "verified"}}
        if path.endswith("/user"):
            return {"id": OWNER, "email_confirmed_at": "verified"}
        return [{"user_id": OWNER}]
    monkeypatch.setattr(accounts, "_request", request)
    monkeypatch.setattr(analytics, "daily", lambda days: [])
    client = TestClient(main.app)
    token = client.post("/api/account/login", json={"email": "admin", "password": "strong-test-password"}).json()["access_token"]
    assert client.get("/api/admin/analytics", headers={"Authorization": "Bearer " + token}).status_code == 200
