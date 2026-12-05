"""Résumé parser, fit, ATS check and the Eligible batch rule. Uses only the synthetic samples in eval/resume/samples."""
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from eval.eligibility_fixture import BENCHMARK_FILTERS
from app import config, engine, facts, filters, main, resume, rules
from app.store import Store
from eval.resume.score import spearman

SAMPLES = Path("eval/resume/samples")
TODAY = date(2026, 12, 4)


def sample(name):
    return (SAMPLES / name).read_bytes()


# --- parsing --------------------------------------------------------------------------------------

def test_pdf_split_name_is_joined_and_dates_column_detected():
    p = resume.parse(sample("sample_split.pdf"), "sample_split.pdf")
    assert p["text"].splitlines()[0] == "ASHA VERMA" and p["split_words_fixed"] == ["VER MA"]
    assert p["extractor"] == "pypdf" and p["orphan_dates"]["pdfminer"] > 0       # pdfminer moves the dates column
    assert p["education"] == p["education"] | {"degree": "B.Tech", "grad_year": 2029,
                                               "institution": "Example Institute of Technology"}
    assert {"education", "experience", "projects", "skills", "certifications"} <= set(p["sections"])
    assert p["contact"]["email"] and p["contact"]["phone"]


def test_docx_with_other_heading_names():
    p = resume.parse(sample("sample_docx.docx"), "sample_docx.docx")
    assert p["extractor"] == "python-docx"
    assert {"education", "experience", "skills", "achievements"} <= set(p["sections"])
    assert p["education"]["grad_year"] == 2027 and p["education"]["institution"] == "Sample University"
    assert p["skills"] == ["Go", "Node.js", "TypeScript", "Kubernetes", "React", "PostgreSQL"]


def test_skill_names_are_normalised():
    assert resume.parse_skills(["Tools: pytorch, scikit learn, Pandas, numpy, ReactJS, postgres"]) == \
        ["PyTorch", "scikit-learn", "pandas", "NumPy", "React", "PostgreSQL"]
    # longest name wins and is consumed: no extra GitHub, SQL or Spring
    assert resume.find_skills("Git/GitHub Actions, Oracle SQL, Spring Boot") == ["Git", "GitHub Actions", "Oracle SQL", "Spring Boot"]
    assert resume.parse_skills(["Languages: Java, C, SQL"]) == ["Java", "C", "SQL"]
    assert "C" not in resume.find_skills("Series C startup")              # single letters only count in lists
    assert resume.parse_skills(["AI: Model Context", "Protocol (MCP), RAG"]) == ["MCP", "RAG"]   # wrapped line


def test_unreadable_files_are_refused():
    with pytest.raises(ValueError):
        resume.parse(b"not a pdf", "notes.txt")


def test_split_words_leave_ordinary_pairs_alone():
    # the other extractor reads one word where this one has two, and never has the parts alone
    assert resume.find_split_words("SRINIV ASAN", {"srinivasan"}) == [("SRINIV", "ASAN")]
    assert resume.find_split_words("SRINIV ASAN", {"srinivasan", "sriniv", "asan"}) == []    # both read the parts
    assert resume.find_split_words("data base design", {"database"}) == []                    # two common words
    assert resume.find_split_words("in to the", set(), {"into"}) == []


# --- batch rule -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text,years", [
    ("Open to 2026/2027 batch only.", [2026, 2027]),
    ("Eligibility: 2027 graduates", [2027]),
    ("Class of 2028", [2028]),
    ("Students graduating in May 2027", [2027]),
    ("Expected graduation between 2026 and 2028", [2026, 2027, 2028]),
    ("2025-2028 graduates may apply", [2025, 2026, 2027, 2028]),
    ("Summer 2027 internship, 12 weeks", []),
    # shapes seen on live boards (4 Dec 2026)
    ("Must be graduating in December 2027 or Spring 2028", [2027, 2028]),
    ("expectation of graduating in December 2027 or spring/summer 2028", [2027, 2028]),
    ("Must be planning on graduating in 2028.", [2028]),
    ("Must be graduating in 2027 or before.", [2021, 2022, 2023, 2024, 2025, 2026, 2027]),
    ("Must be graduating by Summer 2026)", [2020, 2021, 2022, 2023, 2024, 2025, 2026]),
    ("Join our Graduate Program 2027", []),                       # not a graduation year
    ("New graduate Summer 2027 cohort", []),
    ("Students graduating in 2027 or later", []),                 # open-ended: no check
    ("Class of 2027 and beyond", []),
    ("2027 batch onwards", []),
])
def test_batch_years(text, years):
    assert facts.batch_years(text)["years"] == years


def _eval(text, grad):
    f = facts.extract("Software Engineering Intern", text, TODAY)
    return rules.evaluate(f, None, {"grad_year": grad} if grad else None, prefs={"my_batch": True})


def test_eligible_batch_rule():
    text = "Summer 2027 internship, on-site in Bengaluru, India. Stipend ₹60,000 per month. Apply by 28 Feb 2027. {}"
    assert _eval(text.format("2027 batch only."), 2028)["status"] == "rejected"
    assert [c for c in _eval(text.format("2027 batch only."), 2028)["checks"] if c["rule"] == "Eligible batch"][0]["evidence"]
    assert _eval(text.format("2027/2028 batch."), 2028)["status"] == "match"
    base = _eval(text.format(""), 2028)
    assert base["status"] == "match" and all(c["rule"] != "Eligible batch" for c in base["checks"])  # not stated: no check
    assert _eval(text.format("2027 batch only."), None)["status"] == "match"                          # no résumé: no check


# --- fit and ATS ----------------------------------------------------------------------------------

POSTING = """Backend Intern
Requirements:
- Python and SQL
- Experience with Docker
Nice to have:
- Kubernetes
- PyTorch"""


def test_fit_splits_required_and_preferred():
    p = resume.parse(sample("sample_split.pdf"), "sample_split.pdf")
    f = resume.fit(p, POSTING)
    assert f["required"] == {"covered": ["Python", "SQL", "Docker"], "missing": []}
    assert f["preferred"] == {"covered": ["PyTorch"], "missing": ["Kubernetes"]}
    assert f["score"] == round((1.0 * 0.75 + 0.5 * 0.25) * 100)
    assert resume.fit(p, "We like motivated people.")["score"] is None


def test_ats_check_reports_plain_findings():
    p = resume.parse(sample("sample_split.pdf"), "sample_split.pdf")
    a = resume.ats_check(p, POSTING + "\nREST API design, microservices")
    by = {c["check"]: c for c in a["checks"]}
    assert by["Extractors agree"]["result"] == "warn" and "VER MA" in by["Extractors agree"]["items"]
    assert by["Standard sections"]["result"] == "pass"
    assert by["Reading order"]["result"] == "warn"
    assert "Kubernetes" in by["Keyword gap"]["items"]["missing"]
    assert "not any applicant-tracking vendor" in a["disclaimer"]
    words = resume.ats_check(p | {"text": p["text"] + "\nSpearheaded a robust pipeline — fast."}, "")
    w = {c["check"]: c for c in words["checks"]}["Wording"]
    assert w["items"]["em_dashes"] == 1 and {"spearheaded", "robust"} <= set(w["items"]["phrases"])


def test_spearman_with_ties():
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert spearman([1, 1, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486833)
    assert spearman([1, 2], [1, 2]) is None


# --- API ------------------------------------------------------------------------------------------

@pytest.fixture
def api(monkeypatch, tmp_path):
    st = Store(":memory:")
    st.set_setting("filters", BENCHMARK_FILTERS)   # the batch rule is a filter now
    monkeypatch.setattr(main, "store", st)
    monkeypatch.setattr(config, "RESUME_DIR", tmp_path / "resume")
    monkeypatch.setattr(config, "TRACKER_PATH", tmp_path / "applications.xlsx")
    return TestClient(main.app), st


def test_upload_rechecks_listings_and_serves_fit(api):
    client, st = api
    good = "Summer 2027 internship, on-site in Pune, India. Python, SQL. Stipend ₹60,000 per month. Apply by 28 Feb 2027."
    engine.process([{"title": "Data Intern", "company": "A", "url": "https://a.example/1", "text": good + " 2028 batch only."},
                    {"title": "Data Intern", "company": "B", "url": "https://b.example/1", "text": good}], st, demo=False)
    assert {st.listing(i)["status"] for i in (1, 2)} == {"match"}            # no résumé yet: batch not checked
    assert client.get("/api/resume").json() == {"uploaded": False}
    assert client.get("/api/listing/1/fit").json() == {"resume": False}
    r = client.post("/api/resume", content=sample("sample_split.pdf"), headers={"X-Filename": "sample_split.pdf"}).json()
    assert r["uploaded"] and r["education"]["grad_year"] == 2029 and r["listings_rechecked"] == 2
    assert "text" not in r                                                    # the summary never echoes the full text
    assert st.listing(1)["status"] == "rejected" and st.listing(2)["status"] == "match"
    assert (config.RESUME_DIR / "sample_split.pdf").exists()
    fit = client.get("/api/listing/2/fit").json()
    assert fit["fit"]["required"]["covered"] == ["Python", "SQL"] and fit["ats"]["checks"]
    assert client.delete("/api/resume").json()["listings_rechecked"] == 2
    assert st.listing(1)["status"] == "match" and not list(config.RESUME_DIR.glob("*"))


def test_upload_refuses_other_files(api):
    client, _ = api
    assert client.post("/api/resume", content=b"x", headers={"X-Filename": "cv.txt"}).status_code == 422
    assert client.post("/api/resume", content=b"%PDF-1.4 broken", headers={"X-Filename": "cv.pdf"}).status_code == 422
