"""Traffic and caching behaviour: rate limits, request ids, ETags, the changes feed, hashed static files, WAL."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import config, engine, main, observe
from app.assets import assets
from app.store import Store

TOKEN = "test-token-not-a-real-secret"


@pytest.fixture
def api(monkeypatch, tmp_path):
    st = Store(":memory:")
    monkeypatch.setattr(main, "store", st)
    monkeypatch.setattr(config, "INGEST_TOKEN", TOKEN)
    monkeypatch.setattr(config, "TRACKER_PATH", tmp_path / "a.xlsx")
    return TestClient(main.app), st


def test_ingest_is_rate_limited_with_retry_after(api):
    client, _ = api
    codes = [client.post("/api/ingest", json={}, headers={"X-Ingest-Token": "wrong"}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]      # burst of 10, then limited (token not checked)
    r = client.post("/api/ingest", json={})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1 and r.json()["error"] == "rate_limited"


def test_token_bucket_refills():
    b = observe.TokenBucket(capacity=2, per_minute=60)
    assert [b.take("x", now=0), b.take("x", now=0)] == [0, 0]
    assert b.take("x", now=0) == pytest.approx(1.0)
    assert b.take("x", now=1.0) == 0                                    # one token per second came back


def test_request_id_is_echoed_or_generated_and_logged(api, caplog):
    client, _ = api
    observe.log.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="internrank.http"):
            r = client.get("/healthz", headers={"X-Request-ID": "agent-run-42"})
            r2 = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})
    finally:
        observe.log.propagate = False
    assert r.headers["x-request-id"] == "agent-run-42"
    assert r2.headers["x-request-id"] != "bad id with spaces" and len(r2.headers["x-request-id"]) == 12
    rec = [x for x in caplog.records if getattr(x, "path", None) == "/healthz"][0]
    line = json.loads(observe.JsonFormatter().format(rec))
    assert line["status"] == 200 and line["route"] == "GET /healthz" and "ms" in line


def test_list_endpoints_answer_304_to_a_repeat(api):
    client, _ = api
    r = client.get("/api/applications")
    assert r.status_code == 200 and r.headers["etag"].startswith('W/"')
    again = client.get("/api/applications", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    client.post("/api/applications", json={"company": "A", "role": "B"})
    assert client.get("/api/applications", headers={"If-None-Match": r.headers["etag"]}).status_code == 200


def test_changes_feed(api):
    client, st = api
    cur = client.get("/api/changes").json()["cursor"]
    idle = client.get("/api/changes", params={"since": cur})
    assert idle.json() == {"cursor": cur, "new_listings": 0, "applications_changed": 0, "ingest_runs": 0}
    assert client.get("/api/changes", params={"since": cur},
                      headers={"If-None-Match": idle.headers["etag"]}).status_code == 304
    import time; time.sleep(1.1)                                         # timestamps have 1 s resolution
    engine.process([{"title": "X", "company": "Y", "url": "https://y.example/1", "text": "t"}], st, demo=False)
    body = client.get("/api/changes", params={"since": cur}).json()
    assert body["new_listings"] == 1 and body["cursor"] > cur
    assert client.get("/api/changes", params={"since": "yesterday"}).status_code == 422


def test_static_files_are_hashed_and_immutable(api):
    client, _ = api
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache" and "etag" in page.headers
    assert client.get("/", headers={"If-None-Match": page.headers["etag"]}).status_code == 304
    js = assets.url_of["/static/app.js"]
    assert js in page.text and "/static/app.js" not in page.text
    r = client.get(js, headers={"Accept-Encoding": "gzip"})
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers.get("content-encoding") == "gzip"
    css = client.get(assets.url_of["/static/styles.css"]).text
    assert assets.url_of["/static/fonts/roboto-latin-400-normal.woff2"] in css      # fonts hashed inside the CSS
    assert client.get("/static/../app/main.py").status_code == 404


def test_file_database_uses_wal(tmp_path):
    st = Store(str(tmp_path / "w.db"))
    assert st.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    names = {r[0] for r in st.db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"listings_first_seen", "listings_status", "applications_updated", "runs_started"} <= names
