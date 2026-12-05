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
