"""The card details read from a posting's own words (app/describe.py)."""
from app import describe, jobindex, sources

POSTING = """Location: Menlo Park, CA. Apply by 2027-01-01.
About us
Acme is building warehouse robots that pack parcels for online shops around the world.
About the role
Join us for a fun summer!
In this internship you will build the planning service our robots use to choose a route.
Requirements
Strong Python and Rust, plus experience with RAG pipelines.
Pursuing a B.Tech or Master's degree in computer science.
Benefits
Free lunch and a Java coffee bar."""


def test_reads_role_employer_skills_and_degree():
    d = describe.describe("Software Engineering Intern", POSTING, "Acme")
    assert d["about"].startswith("In this internship you will build the planning service")
    assert d["company_about"].startswith("Acme is building warehouse robots")
    assert d["skills"] == ["Python", "Rust", "RAG"] and d["skills_required"]      # the coffee bar isn't a skill
    assert d["degree"] == ["B.Tech", "Master's"]


def test_ordinary_words_are_not_technologies_or_degrees():
    text = ("Spring 2027 internship. You will excel with the rest of the team and express interest early. "
            "You will be a spark of energy and be ready to master new things, scrum master included.")
    d = describe.describe("Marketing Intern", text, "Acme")
    assert d["skills"] == [] and d["degree"] == []


def test_languages_that_are_also_words_need_their_context():
    assert describe.posting_skills("Experience in Python, Go or Rust") == ["Python", "Go", "Rust"]
    assert describe.posting_skills("Own our Go to market plan and respond with swift action") == []
    assert describe.posting_skills("MERN stack, Microsoft Excel and Swift") == ["MERN", "Excel", "Swift"]


def test_nothing_stated_gives_nothing():
    d = describe.describe("Intern", "", "Acme")
    assert d == {"about": None, "company_about": None, "skills": [], "skills_required": False, "degree": []}


def test_index_cards_carry_the_details_and_greenhouse_its_posting_date():
    leads = sources.from_greenhouse({"jobs": [{"title": "Software Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                                               "first_published": "2026-11-12T11:42:52-05:00", "updated_at": "2026-12-02T12:22:11-05:00",
                                               "content": "<p>You will write Python services for our internship program.</p>"}]}, "Acme")
    card = jobindex.build_row(leads[0], __import__("datetime").date(2026, 12, 5))["card"]
    assert card["published_at"].startswith("2026-11-12") and card["skills"] == ["Python"]
    out = jobindex.public_card(card)
    assert out["skills"] == ["Python"] and out["about"].startswith("You will write Python")
