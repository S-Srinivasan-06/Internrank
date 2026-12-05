"""Turning job boards' location strings into countries and places, and filtering on them in two levels."""
import pytest

from app import places


@pytest.mark.parametrize("raw,cities,countries", [
    ("Indianapolis, IN", ["Indianapolis"], ["US"]),                     # IN here is Indiana, not India
    ("Foster City, CA", ["Foster City"], ["US"]),                        # California, not Canada
    ("Zurich, CH", ["Zurich"], ["CH"]),
    ("Bangalore, Karnataka", ["Bengaluru"], ["IN"]),
    ("Zurich, Zürich, Switzerland", ["Zurich"], ["CH"]),
    ("München, Bayern, Deutschland", ["Munich"], ["DE"]),
    ("Canada; United Kingdom; United States", [], ["CA", "GB", "US"]),
    ("San Francisco, CA • New York, NY", ["San Francisco", "New York"], ["US"]),
    ("Remote - UK", [], ["GB"]),
    ("US-CA-Menlo Park", ["Menlo Park"], ["US"]),
    ("New York, New York, United States", ["New York"], ["US"]),
    ("New York City", ["New York"], ["US"]),
    ("Toronto, ON, CA", ["Toronto"], ["CA"]),
    ("Mumbai / Bangalore", ["Mumbai", "Bengaluru"], ["IN"]),
    ("Hybrid - San Francisco, CA", ["San Francisco"], ["US"]),
    ("Washington, D.C.", ["Washington DC"], ["US"]),
    ("Atlanta, Georgia, United States", ["Atlanta"], ["US"]),
    ("Seattle, Washington", ["Seattle"], ["US"]),
    ("Honolulu, HI", ["Honolulu"], ["US"]),
    ("Smalltown, TX", ["Smalltown"], ["US"]),
    ("Valletta, Malta", ["Valletta"], ["MT"]),
    ("Sweden,  UK,  USA", [], ["SE", "GB", "US"]),
    ("Hong Kong; Shanghai; Singapore", ["Hong Kong", "Shanghai", "Singapore"], ["HK", "CN", "SG"]),
    ("In-Office", [], []),
    ("Europe, EMEA", [], []),
    ("", [], []),
])
def test_parse(raw, cities, countries):
    out = places.parse([raw])
    assert [p["city"] for p in out["places"]] == cities
    assert out["countries"] == countries


def posting(mode, countries, cities=(), allowed=None):
    return {"id": 1, "title": "Intern", "company": "A", "text": "", "source_type": "ats", "deadline": None,
            "facts": {"role_type": "engineering", "location": {"mode": mode, "country": countries[0] if countries else None,
                      "remote_allowed": allowed, "countries": list(countries),
                      "places": [{"city": c, "country": k} for c, k in cities]}}}


def test_two_levels_a_city_narrows_only_its_own_country():
    from app import filters
    pick = {"countries": ["US", "GB"], "places": ["New York|US"]}
    ny, sf = posting("onsite", ["US"], [("New York", "US")]), posting("onsite", ["US"], [("San Francisco", "US")])
    london = posting("onsite", ["GB"], [("London", "GB")])
    assert filters.classify(ny, pick) == ([], []) and filters.classify(london, pick) == ([], [])
    assert filters.classify(sf, pick)[0][0]["detail"] == "In San Francisco, not a place you chose."
    assert filters.classify(posting("onsite", ["US"]), pick)[1][0]["detail"] == "City not stated"
    assert filters.classify(posting("onsite", []), pick)[1][0]["detail"].startswith("Country not stated")
    # places in two countries, no country ticked: either one
    two = {"places": ["Bengaluru|IN", "London|GB"]}
    assert filters.classify(london, two) == ([], []) and filters.classify(ny, two)[0]


def test_remote_roles_count_for_a_country_they_allow():
    from app import filters
    pick = {"countries": ["IN"]}
    assert filters.classify(posting("remote", [], allowed=["*"]), pick) == ([], [])
    assert filters.classify(posting("remote", ["IN"], allowed=["IN"]), pick) == ([], [])
    assert filters.classify(posting("remote", ["US"], allowed=["US"]), pick)[0]
    assert filters.classify(posting("remote", []), pick)[1]
    # a city means postings in that city: remote roles don't come in through it
    city = {"countries": ["IN"], "places": ["Bengaluru|IN"]}
    assert filters.classify(posting("remote", ["IN"], allowed=["IN"]), city)[0]
    assert filters.classify(posting("onsite", ["IN"], [("Bengaluru", "IN")]), city) == ([], [])
    assert filters.classify(posting("onsite", ["IN"], [("Pune", "IN")]), city)[0]
    # with another country picked whole, its remote roles still count
    both = {"countries": ["IN", "US"], "places": ["Bengaluru|IN"]}
    assert filters.classify(posting("remote", ["US"], allowed=["US"]), both) == ([], [])
    assert filters.classify(posting("onsite", ["US", "IN"], [("Bengaluru", "IN")]), {"countries": ["IN"]}) == ([], [])


def test_counts_apply_the_other_filters_but_not_their_own():
    from app import filters
    a = posting("onsite", ["US"], [("New York", "US")]); b = posting("hybrid", ["IN"], [("Pune", "IN")])
    out = filters.facets([(a, False), (b, False), (posting("onsite", ["GB"]), True)],
                         {"countries": ["IN"], "work_mode": "hybrid"})
    assert {c["code"]: c["n"] for c in out["countries"]} == {"IN": 1}       # US posting is on-site: other filter
    assert out["work_mode"] == {"hybrid": 1}                                 # under "India", ignoring work mode
    assert filters.merge({"country": "india"})["countries"] == ["IN"]


def test_board_location_field_sets_countries_and_places():
    from datetime import date
    from app import facts
    f = facts.apply_structured(facts.extract("Intern", "Work with us in the USA.", date(2026, 12, 5)),
                               {"locations": ["Mumbai / Bangalore"]}, date(2026, 12, 5))
    assert f["location"]["countries"] == ["IN"] and [p["city"] for p in f["location"]["places"]] == ["Mumbai", "Bengaluru"]


@pytest.mark.parametrize("raw,code,shown", [("Hayward, CA", "US", "United States"), ("Indianapolis, IN", "US", "United States"),
                                            ("Zurich, CH", "CH", "Switzerland"), ("Toronto, ON, CA", "CA", "Canada")])
def test_card_text_and_filter_agree_on_the_country(raw, code, shown):
    from datetime import date
    from app import jobindex, sources
    lead = sources.from_greenhouse({"jobs": [{"title": "Intern", "absolute_url": "https://x.test/1",
                                              "location": {"name": raw}, "content": "Work on APIs."}]}, "Acme")[0]
    card = jobindex.build_row(lead | {"source": "Greenhouse board: acme"}, date(2026, 12, 5))["card"]
    loc = card["facts"]["location"]
    assert loc["country"] == code and loc["countries"] == [code] and card["location_summary"].endswith(shown)
