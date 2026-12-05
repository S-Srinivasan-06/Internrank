"""Résumé reading with a model on top of the local parser, and editable skills. Made-up data only; no real calls."""
import json

import pytest
from fastapi.testclient import TestClient

from app import config, llm, main, resume, resume_ai, skills_edit
from app.store import Store

GOOD = {"degree": "B.Tech in Computer Science", "institution": "Example Institute", "grad_year": 2027,
        "sections": ["education", "skills", "bogus"], "links": ["GitHub"], "skills": ["React.js", "postgres", "Quantum Widgets"]}
LOCAL = {"filename": "a.pdf", "extractor": "pdfminer", "split_words_fixed": [], "sections": {"contact": ["x"]},
         "contact": {"email": True, "phone": False, "links": []},
         "education": {"degree": None, "institution": None, "grad_year": None, "evidence": None},
         "skills": [], "all_skills": ["Python"], "suggested_keywords": [], "text": "Python"}


@pytest.mark.parametrize("line,section", [("E DUCATION", "education"), ("S K I L L S", "skills"), ("EDUCATION ______", "education"),
                                          ("\u25aa Projects:", "projects"), ("T ECHNICAL S KILLS", "skills"),
                                          ("I skill people", None), ("Education was my focus this year", None), ("pro jects", None)])
def test_headings_survive_pdf_text_mangling(line, section):
    assert resume.heading_of(line) == section


def test_model_fields_are_checked_and_named_like_the_vocabulary():
    out = resume_ai.validate(GOOD)
    assert out["skills"] == ["React", "PostgreSQL", "Quantum Widgets"] and out["sections"] == ["education", "skills"]
    assert resume_ai.validate(GOOD | {"grad_year": 3025})["grad_year"] is None
    assert resume_ai.validate("junk") is None and resume_ai.validate({"skills": []}) is None


def test_model_reading_enriches_the_local_profile_and_failure_keeps_it(monkeypatch):
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(resume, "parse", lambda data, name: dict(LOCAL))
    asked = []
    monkeypatch.setattr(llm, "generate", lambda prompt, **kw: asked.append(kw["model_name"]) or "```json\n" + json.dumps(GOOD) + "\n```")
    p = resume_ai.parse(b"%PDF-1.4", "a.pdf", True)
    assert p["education"]["grad_year"] == 2027 and p["all_skills"] == ["React", "PostgreSQL", "Quantum Widgets", "Python"]
    assert p["read_by"] == config.RESUME_MODELS[0] and asked == config.RESUME_MODELS[:1]
    asked.clear()
    monkeypatch.setattr(llm, "generate", lambda prompt, **kw: asked.append(kw["model_name"]))
    p = resume_ai.parse(b"%PDF-1.4", "a.pdf", True)
    assert p["all_skills"] == ["Python"] and "unavailable" in p["reader_note"] and asked == config.RESUME_MODELS
    asked.clear()
    assert "read_by" not in resume_ai.parse(b"%PDF-1.4", "a.pdf", False) and asked == []        # no consent, no call
    with pytest.raises(ValueError):
        resume_ai.parse(b"\x89PNG", "a.png", False)


def test_adding_and_removing_skills_survives_a_new_upload(monkeypatch):
    p = skills_edit.apply(LOCAL, ["react.js", "Docker"], ["Python"])
    assert p["all_skills"] == ["React", "Docker"] and p["added_skills"] == ["React", "Docker"] and p["removed_skills"] == ["Python"]
    again = skills_edit.carry_over(dict(LOCAL, all_skills=["Python", "Java"]), p)
    assert again["all_skills"] == ["Java", "React", "Docker"]
    monkeypatch.setattr(main, "store", Store(":memory:"))
    monkeypatch.setattr(skills_edit, "_posting_skill_sets", lambda: [frozenset({"Python", "Docker"})] * 3)
    c = TestClient(main.app)
    assert c.post("/api/resume/skills", json={"add": ["Go"]}).status_code == 404
    main.store.set_setting("resume", LOCAL | {"all_skills": ["Python"]})
    assert c.post("/api/resume/skills", json={"add": ["Golang"]}).json()["added_skills"] == ["Go"]
    s = c.get("/api/resume/suggestions").json()
    assert s["suggested"][0] == {"skill": "Docker", "postings": 3} and "Go" not in s["vocabulary"]


def test_the_extractor_that_keeps_the_headings_wins(monkeypatch):
    good = "Asha Verma\nEducation\nB.Tech, Example Institute 2023 - 2027\nTechnical Skills\nPython, SQL\nProjects\nChat app"
    run_together = "Asha Verma Education B.Tech, Example Institute 2023 - 2027 Technical Skills Python, SQL Projects Chat app"
    monkeypatch.setattr(resume, "_pdf_texts", lambda data: {"pypdf": good, "pdfminer": run_together})
    p = resume.parse(b"%PDF-1.4", "a.pdf")
    assert p["extractor"] == "pypdf" and p["education"]["degree"] == "B.Tech" and p["education"]["grad_year"] == 2027
    assert {"education", "skills", "projects"} <= set(p["sections"]) and p["skills"] == ["Python", "SQL"]
