import sys
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import config, engine, main, tracker
from app.store import Store

TOKEN = "test-token-not-a-real-secret"


@pytest.fixture
def api(monkeypatch, tmp_path):
    st = Store(":memory:")
    monkeypatch.setattr(main, "store", st)
    monkeypatch.setattr(config, "INGEST_TOKEN", TOKEN)
    monkeypatch.setattr(config, "TRACKER_PATH", tmp_path / "out" / "applications.xlsx")
    return TestClient(main.app), st


def ingest(client, *urls):
    body = {"agent": "dots", "run_id": "r1", "checked_at": "2026-12-04T09:00:00+05:30",
            "postings": [{"title": f"ML Intern {i}", "company": "Acme", "url": u} for i, u in enumerate(urls)]}
    assert client.post("/api/ingest", json=body, headers={"X-Ingest-Token": TOKEN}).status_code == 200


# --- Inbox: stored listings without a search -------------------------------------------------------

def test_inbox_lists_agent_postings_with_paging(api):
    client, st = api
    engine.process([{"title": "Board role", "company": "B", "url": "https://b.example/1", "text": "x"}], st, demo=False)
    engine.process([{"title": "Demo role", "company": "D", "url": "https://d.example/1", "text": "x"}], st, demo=True)
    ingest(client, "https://acme.example/1", "https://acme.example/2", "https://acme.example/3")
    r = client.get("/api/listings", params={"source": "agent"}).json()
    assert r["total"] == 3 and {i["company"] for i in r["items"]} == {"Acme"}
    assert client.get("/api/listings").json()["total"] == 4           # board + agent, never demo
    page = client.get("/api/listings", params={"source": "agent", "limit": 2, "offset": 2}).json()
    assert len(page["items"]) == 1 and page["total"] == 3
    assert client.get("/api/listings", params={"limit": 500}).status_code == 422


# --- applications -------------------------------------------------------------------------------

def test_mark_applied_prefills_from_the_listing_and_is_idempotent(api):
    client, st = api
    ingest(client, "https://acme.example/1")
    lid = client.get("/api/listings").json()["items"][0]["id"]
    r = client.post("/api/applications", json={"listing_id": lid}).json()
    a = r["application"]
    assert (a["company"], a["role"], a["url"], a["status"]) == ("Acme", "ML Intern 0", "https://acme.example/1", "Applied")
    assert a["applied_on"] == engine.today_ist().isoformat() and a["stale"] is False
    assert r["export"]["ok"] is True and r["existing"] is False
    again = client.post("/api/applications", json={"listing_id": lid}).json()
    assert again["existing"] is True and again["application"]["id"] == a["id"]
    assert len(client.get("/api/applications").json()) == 1
    assert client.get("/api/listings").json()["items"][0]["application_status"] == "Applied"


def test_manual_application_needs_company_and_role(api):
    client, _ = api
    assert client.post("/api/applications", json={"role": "SDE Intern"}).status_code == 422
    r = client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern", "status": "Saved"}).json()
    assert r["application"]["applied_on"] is None                       # saved, not applied yet
    assert client.post("/api/applications", json={"listing_id": 999}).status_code == 404


def test_inline_status_edit_and_validation(api):
    client, st = api
    aid = client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern"}).json()["application"]["id"]
    before = st.application(aid)["updated_at"]
    r = client.patch(f"/api/applications/{aid}", json={"status": "Interview", "next_step": "Round 2",
                                                        "next_date": "2026-12-20"})
    a = r.json()["application"]
    assert (a["status"], a["next_step"], a["next_date"]) == ("Interview", "Round 2", "2026-12-20")
    assert a["updated_at"] >= before
    assert client.patch(f"/api/applications/{aid}", json={"status": "Hired"}).status_code == 422
    assert client.patch(f"/api/applications/{aid}", json={"status": None}).status_code == 422
    assert client.patch(f"/api/applications/{aid}", json={"url": "javascript:x"}).status_code == 422
    assert client.patch("/api/applications/999", json={"notes": "x"}).status_code == 404
    assert client.delete(f"/api/applications/{aid}").json()["ok"] is True
    assert client.get("/api/applications").json() == []


def test_stale_after_21_days_without_an_update(api):
    client, st = api
    aid = client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern"}).json()["application"]["id"]
    old = (datetime.now(timezone.utc) - timedelta(days=22)).isoformat(timespec="seconds")
    st.db.execute("UPDATE applications SET updated_at=? WHERE id=?", (old, aid))
    assert client.get("/api/applications").json()[0]["stale"] is True
    client.patch(f"/api/applications/{aid}", json={"notes": "followed up"})   # any update resets the clock
    assert client.get("/api/applications").json()[0]["stale"] is False
    st.db.execute("UPDATE applications SET updated_at=?, status='Interview' WHERE id=?", (old, aid))
    assert client.get("/api/applications").json()[0]["stale"] is False        # only "Applied" goes stale
    assert tracker.is_stale({"status": "Applied", "updated_at": old}) is True


# --- the spreadsheet ------------------------------------------------------------------------------

def test_export_workbook_structure(api):
    client, _ = api
    client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern", "applied_on": "2026-11-01",
                                           "next_date": "2026-12-20", "notes": "referral"})
    client.post("/api/applications", json={"company": "Gamma", "role": "ML Intern", "status": "Offer"})
    wb = load_workbook(config.TRACKER_PATH)          # formulas come back as text: openpyxl does not calculate
    ws = wb["Applications"]
    assert [c.value for c in ws[1]] == [h for h, _, _ in tracker.COLUMNS]
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:L3"
    rows = {ws.cell(r, 2).value: r for r in (2, 3)}
    r = rows["Beta"]
    assert ws.cell(r, 5).value.date() == date(2026, 11, 1) and ws.cell(r, 5).number_format == "dd mmm yyyy"
    assert ws.cell(r, 11).number_format == "dd mmm yyyy hh:mm"
    assert ws.cell(r, 12).value == f'=IF(AND($D{r}="Applied",TODAY()-INT($K{r})>21),"Ghosted?","")'
    (dv,) = ws.data_validations.dataValidation
    assert dv.type == "list" and dv.formula1 == '"' + ",".join(tracker.STATUSES) + '"' and str(dv.sqref) == "D2:D3"
    rules = [rule.formula[0] for cf in ws.conditional_formatting for rule in cf.rules]
    assert {f'$D2="{s}"' for s in tracker.STATUSES} <= set(rules)
    sm = wb["Summary"]
    assert sm["B2"].value == "=COUNTIF(Applications!$D$2:$D$3,A2)"           # data rows only
    labels = {sm.cell(i, 1).value: sm.cell(i, 2).value for i in range(11, 16)}
    assert labels["Total"] == "=SUM(B2:B9)"
    assert labels["Response rate"] == '=IF(B12=0,"",B13/B12)'
    # header row excluded, and "~?" so the ? is literal, not a COUNTIF wildcard
    assert sm["B15"].value == '=COUNTIF(Applications!$L$2:$L$3,"Ghosted~?")'
    assert sm["A12"].value.startswith("Sent") and sm["A13"].value.startswith("Responded") and sm["B14"].number_format == "0%"


def test_any_export_failure_keeps_the_change_and_answers_200(api):
    client, st = api
    aid = client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern"}).json()["application"]["id"]
    blocker = config.TRACKER_PATH.with_name("applications.tmp.xlsx")
    blocker.mkdir()                                  # a real failure: the temp file can't be written
    r = client.patch(f"/api/applications/{aid}", json={"status": "Interview"})
    assert r.status_code == 200
    assert r.json()["export"]["ok"] is False and "saved in the app" in r.json()["export"]["error"]
    assert st.application(aid)["status"] == "Interview"
    blocker.rmdir()
    assert client.post("/api/applications/export").json()["ok"] is True


def test_concurrent_mark_applied_returns_the_existing_row(api, monkeypatch):
    client, st = api
    ingest(client, "https://acme.example/1")
    lid = client.get("/api/listings").json()["items"][0]["id"]
    first = client.post("/api/applications", json={"listing_id": lid}).json()["application"]
    # simulate the other request: its existence check ran before this row was inserted, so it saw nothing,
    # then its INSERT hits the unique index
    calls = []
    def check_then_real(_lid, real=Store.application_for_listing):
        calls.append(_lid)
        return None if len(calls) == 1 else real(st, _lid)
    monkeypatch.setattr(st, "application_for_listing", check_then_real)
    r = client.post("/api/applications", json={"listing_id": lid})
    assert r.status_code == 200 and r.json()["existing"] is True and r.json()["application"]["id"] == first["id"]
    assert len(st.applications()) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file locking")
def test_locked_workbook_does_not_lose_the_change(api):
    client, st = api
    client.post("/api/applications", json={"company": "Beta", "role": "SDE Intern"})
    with open(config.TRACKER_PATH, "rb"):         # held open, like Excel does: Windows refuses the swap
        r = client.post("/api/applications", json={"company": "Gamma", "role": "ML Intern"}).json()
    assert r["export"]["ok"] is False and "open in another program" in r["export"]["error"]
    assert len(st.applications()) == 2           # the database has it
    assert not list(config.TRACKER_PATH.parent.glob("*.tmp.xlsx"))
    assert client.post("/api/applications/export").json() == {"ok": True, "path": str(config.TRACKER_PATH), "rows": 2}
