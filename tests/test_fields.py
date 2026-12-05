"""The Field filter: postings sorted into fields of work from their titles."""
from app import fields, filters


def card(title, role_type="engineering"):
    return {"title": title, "facts": {"role_type": role_type, "location": {"mode": None, "places": [], "countries": []},
                                      "pay": {"status": "unknown"}, "opening": {}, "batch": {}, "campus": {}}}


def test_titles_land_in_their_fields():
    assert fields.fields_of("Marketing Intern, Europe (B2B Events & Growth)") == ["marketing"]
    assert fields.fields_of("Software Engineering Intern, Backend") == ["software"]
    assert "ai" in fields.fields_of("Machine Learning Engineer Intern")
    assert fields.fields_of("Customer Experience Associate") == ["support"]
    assert fields.fields_of("Tax & Accounting Intern") == ["finance"]
    assert fields.fields_of("it is a nice place") == ["other"]          # "IT" only in capitals
    assert fields.fields_of("Summer Intern", "research") == ["research"]


def test_filter_and_counts_agree():
    marketing, backend = card("Brand Marketing Intern"), card("Backend Engineer Intern")
    assert filters.classify(marketing, {"fields": ["marketing"]})[0] == []
    assert filters.classify(backend, {"fields": ["marketing"]})[0][0]["rule"] == "Field"
    assert filters.classify(backend, {"fields": ["marketing", "software"]})[0] == []
    out = filters.facets([(marketing, False), (backend, False)], {"fields": ["marketing"]})
    counts = {f["id"]: f["n"] for f in out["fields"]}
    assert counts == {"marketing": 1, "software": 1}      # each count is what picking it would show
    assert filters.merge({"fields": ["marketing", 3]})["fields"] == []          # bad values never reach a search
