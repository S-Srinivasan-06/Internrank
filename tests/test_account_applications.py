"""The application tracker follows a signed-in user: newest change wins, removals stay removed, owner token only."""
import httpx
from fastapi.testclient import TestClient

from app import accounts, config, main

OWNER = "11111111-1111-1111-1111-111111111111"


def item(n, updated, **kw):
    return {"id": n, "company": "Acme", "role": f"Role {n}", "url": f"https://x.test/{n}", "updated": updated} | kw


def test_merge_newest_wins_and_removals_stick():
    stored = [item(1, 10, status="Applied"), item(2, 50, deleted=True)]
    sent = [item(1, 20, status="Interview", url="https://www.x.test/1?utm=a"), item(2, 40), item(3, 5)]
    out = {accounts.application_key(i): i for i in accounts.merge_applications(stored, sent)}
    assert out["x.test/1"]["status"] == "Interview" and out["x.test/2"]["deleted"] and "x.test/3" in out and len(out) == 3


def test_sync_route_uses_the_users_token_and_writes_the_merge(monkeypatch):
    monkeypatch.setattr(config, "ACCOUNTS", True)
    monkeypatch.setattr(config, "HOSTED", True)
    calls = []

    def fake(method, path, token=None, **kw):
        calls.append((method, path, token, kw))
        if path == "/auth/v1/user":
            return {"id": OWNER, "email_confirmed_at": "2026-01-01"}
        return [{"items": [item(1, 10)]}] if method == "GET" else [{}]
    monkeypatch.setattr(accounts, "_request", fake)
    c = TestClient(main.app)
    r = c.put("/api/account/applications", json={"items": [item(2, 20)]}, headers={"Authorization": "Bearer tok"})
    assert r.status_code == 200 and {i["id"] for i in r.json()["items"]} == {1, 2}
    post = [k for m, p, t, k in calls if m == "POST"][0]
    assert post["json"]["user_id"] == OWNER and all(t == "tok" for m, p, t, k in calls)
    assert c.put("/api/account/applications", json={"items": []}).status_code == 401
    bad = {"items": [item(1, 1, status="Hacked")]}
    assert c.put("/api/account/applications", json=bad, headers={"Authorization": "Bearer tok"}).status_code == 422
