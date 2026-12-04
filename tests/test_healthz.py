from fastapi.testclient import TestClient

from app import main
from app.store import Store


def client(monkeypatch, st):
    monkeypatch.setattr(main, "store", st)
    return TestClient(main.app)   # not used as a context manager, so the scheduler loop never starts


def test_healthz_ok(monkeypatch):
    r = client(monkeypatch, Store(":memory:")).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


def test_healthz_reports_unavailable_database_without_details(monkeypatch, tmp_path):
    st = Store(str(tmp_path / "health.db"))
    st.db.close()   # a real SQLite failure: queries on a closed connection raise sqlite3.ProgrammingError
    r = client(monkeypatch, st).get("/healthz")
    assert r.status_code == 503
    assert r.json() == {"status": "error", "database": "unavailable"}
    assert "health.db" not in r.text and "Error" not in r.text
