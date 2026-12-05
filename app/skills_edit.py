"""Skills the user adds or removes on their profile, and what to suggest."""
from __future__ import annotations

from collections import Counter

from . import jobindex, resume, resume_ai

_cache = {"version": object(), "sets": []}


def apply(profile: dict, add: list[str], remove: list[str]) -> dict:
    added = list(profile.get("added_skills") or [])
    removed = list(profile.get("removed_skills") or [])
    every = list(profile.get("all_skills") or [])
    drop = {s.strip().lower() for s in remove}
    for skill in [s for s in every if s.lower() in drop]:
        every.remove(skill)
        if skill in added:
            added.remove(skill)
        elif skill not in removed:
            removed.append(skill)
    for skill in resume_ai.canonical_skills(add):
        removed = [s for s in removed if s.lower() != skill.lower()]
        if skill.lower() not in {s.lower() for s in every}:
            every.append(skill)
            added.append(skill)
    listed = [s for s in profile.get("skills") or [] if s in every]
    return profile | {"all_skills": every[:150], "added_skills": added[:80], "removed_skills": removed[:80], "skills": listed,
                      "suggested_keywords": resume.suggested_keywords(every)}


def carry_over(parsed: dict, old: dict | None) -> dict:
    """A new upload keeps the skills you added and stays without the ones you removed."""
    if not old or not (old.get("added_skills") or old.get("removed_skills")):
        return parsed
    out = apply(parsed, old.get("added_skills") or [], old.get("removed_skills") or [])
    return out | {"removed_skills": old.get("removed_skills") or []}


def _posting_skill_sets() -> list[frozenset]:
    jobindex.INDEX.ensure()
    if _cache["version"] != jobindex.INDEX.version:
        _cache["sets"] = [frozenset(resume.find_skills(blob[:4000])) for blob in jobindex.INDEX.blobs]
        _cache["version"] = jobindex.INDEX.version
    return _cache["sets"]


def suggestions(profile: dict, top: int = 12) -> dict:
    have = set(profile.get("all_skills") or [])
    asked = Counter()
    try:
        sets = _posting_skill_sets()
    except Exception:           # the job list is unavailable: the box still completes names
        sets = []
    for wanted in sets:
        if len(wanted & have) >= (2 if len(have) >= 6 else 1):  # postings like the ones you would apply to
            asked.update(wanted - have)
    return {"suggested": [{"skill": s, "postings": n} for s, n in asked.most_common(top)],
            "vocabulary": sorted((s for s in resume.SKILLS if s not in have), key=str.lower)}
