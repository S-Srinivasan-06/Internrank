"""Filters, counts and cards agree: every listing is in exactly one of Matches, To verify or Filtered out, and a
filter the posting can't answer puts it under To verify with that reason (the reviewer's Hybrid case)."""
from fastapi.testclient import TestClient

from app import filters, main


def reference(f):
    return TestClient(main.app).post("/api/search", json={"query": "Reference list", "reference_only": True,
                                                          "snapshot": True, "filters": f}).json()


def test_hybrid_on_the_reference_list_accounts_for_every_lead():
    everything = reference({})
    n = sum(everything["totals"].values())
    r = reference({"work_mode": "hybrid"})
    assert sum(r["totals"].values()) == n                           # nothing silently disappears
    aalto = [c for c in r["needs_verification"] if "Aalto" in c["company"]]
    assert aalto and any(x["detail"] == "Hybrid work mode unconfirmed" for x in aalto[0]["reasons"])
    for c in r["match"]:
        assert c["work_mode"] == "hybrid"
    assert all(c["work_mode"] not in (None, "hybrid") for c in r["rejected"] if
               any(x["rule"] == "Work mode" for x in c["reasons"]))


def test_known_modes_pass_or_fail_and_several_modes_mean_either():
    item = {"id": 1, "title": "Intern", "company": "Acme", "text": "", "source_type": "ats", "deadline": None,
            "facts": {"location": {"mode": "onsite", "country": "IN", "remote_allowed": None}, "role_type": "engineering"}}
    assert filters.classify(item, {"work_mode": "hybrid"})[0][0]["detail"] == "On-site, not hybrid."
    assert filters.classify(item, {"work_mode": ["hybrid", "onsite"]}) == ([], [])
    hybrid = item | {"facts": item["facts"] | {"location": {"mode": "hybrid", "country": "IN", "remote_allowed": None}}}
    assert filters.classify(hybrid, {"work_mode": "hybrid"}) == ([], [])


def test_sort_contract_known_first_ties_stable_unknown_last():
    from app import jobindex
    rows = [{"id": "d", "status": "match", "source_type": "ats", "pay_monthly_inr": None},
            {"id": "c", "status": "match", "source_type": "aggregator", "pay_monthly_inr": 90000},   # higher-paid repost
            {"id": "b", "status": "match", "source_type": "ats", "pay_monthly_inr": 50000},          # lower-paid direct
            {"id": "a2", "status": "match", "source_type": "ats", "pay_monthly_inr": 50000},         # equal stipend
            {"id": "v", "status": "needs_verification", "source_type": "ats", "pay_monthly_inr": 99000}]
    once = [r["id"] for r in jobindex.order(list(rows), "stipend")]
    assert once == ["c", "a2", "b", "d", "v"]                    # amount wins over source; ties by id; unknown last
    assert [r["id"] for r in jobindex.order(list(reversed(rows)), "stipend")] == once      # same after reload
    dl = [{"id": "x", "status": "match", "deadline": "2020-01-01"}, {"id": "y", "status": "match", "deadline": None},
          {"id": "z", "status": "match", "deadline": "2099-01-01"}]
    assert [r["id"] for r in jobindex.order(dl, "deadline")] == ["z", "x", "y"]          # closed after open, none last


def test_pay_text_shows_the_employers_figure():
    from app import jobindex
    assert jobindex.pay_text({"status": "known", "min": 46, "max": 46, "currency": "USD", "period": "hour"}) == "USD 46/hour"
    assert jobindex.pay_text({"status": "known", "min": 40000, "currency": "INR", "period": "month"}) is None
