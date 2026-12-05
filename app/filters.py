"""Filters you choose. Nothing is applied unless you turn it on.

Two kinds:
- Rule filters map onto the per-listing checks in rules.py (pay, campus, India, start date, visa, open, batch).
  The checks are always computed and shown on the listing; a filter decides whether a failed check hides it.
  An active filter that the posting can't answer ("pay not stated") puts it under "To verify", or hides it in
  strict mode.
- Plain filters narrow or sort the list: work mode, role, country, source type, deadline window, posted within,
  companies, words, fit score, already applied.

Preferences are saved in the local database (settings "filters"), so search, the Inbox, saved searches and agent
ingest all use the same ones. ORIGINAL_RULES is the old fixed rule set, available as a one-click preset.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from . import config
from .facts import next_summer

DEFAULTS: dict = {
    # rule filters (all off: "remove hard rules")
    "paid_only": False, "off_campus": False, "min_stipend_engineering": 0, "min_stipend_research": 0,
    "pay_stated_only": False, "remote_india": False, "summer_year": 0, "visa_if_overseas": False,
    "open_only": False, "my_batch": False, "strict": False,
    # plain filters
    "work_mode": "any",            # any | remote | onsite | hybrid | in_person
    "role_type": "any",            # any | engineering | research
    "country": "any",              # any | india | outside_india
    "source_types": [],            # subset of direct, ats, university, aggregator; empty = all
    "deadline_within_days": 0,     # 0 = any
    "hide_no_deadline": False,
    "posted_within_days": 0,       # source publication date; missing dates do not pass
    "schedule": "any",
    "duration_months": 0,
    "opening": "any",
    "companies_include": "",       # comma-separated, matched anywhere in the company name
    "companies_exclude": "",
    "title_any": "",               # title must contain one of these words
    "exclude_words": "",           # title or text must not contain any of these
    "min_fit": 0,                  # needs a résumé; 0 = off
    "hide_applied": False,
    "hide_removed": True,          # postings their board no longer lists (filled or taken down)
    "sort": "relevance",           # relevance | stipend | deadline | newest | duration | fit
}
ORIGINAL_RULES = DEFAULTS | {
    "paid_only": True, "off_campus": True, "min_stipend_engineering": config.FLOOR_ENGINEERING,
    "min_stipend_research": config.FLOOR_RESEARCH, "remote_india": True, "summer_year": next_summer(),
    "visa_if_overseas": True, "open_only": True, "my_batch": True}
SOURCE_TYPES = ("direct", "ats", "university", "aggregator")
SORTS = ("relevance", "stipend", "deadline", "newest", "duration", "fit")

# rule filter -> the check(s) in rules.py it turns on
RULE_OF = {"paid_only": ["Paid"], "off_campus": ["Off-campus"], "remote_india": ["Work from India"],
           "summer_year": ["Summer start"], "visa_if_overseas": ["Visa / work permit"], "open_only": ["Open"],
           "my_batch": ["Eligible batch"]}


def merge(prefs: dict | None) -> dict:
    """Known keys with the right type only: a client can't crash a search with {"min_fit": "x"}."""
    out = dict(DEFAULTS)
    prefs = dict(prefs or {})
    if prefs.pop("summer_2027", None) is True and not prefs.get("summer_year"):      # preferences saved earlier
        prefs["summer_year"] = next_summer()
    for k, v in prefs.items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        if isinstance(d, bool):
            ok = isinstance(v, bool)
        elif isinstance(d, int):
            ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10_000_000
        elif isinstance(d, list):
            ok = isinstance(v, list) and all(isinstance(x, str) for x in v)
        else:
            ok = isinstance(v, str) and len(v) <= 500
        if ok:
            out[k] = v
    return out


def active_rules(prefs: dict) -> set[str]:
    p = merge(prefs)
    on = {rule for key, rules in RULE_OF.items() if p[key] for rule in rules}
    if p["min_stipend_engineering"] or p["min_stipend_research"] or p["pay_stated_only"]:
        on.add("Stipend")
    if p["summer_year"] or p["visa_if_overseas"] or p["remote_india"]:
        on |= {"Work mode", "Location"}      # can't judge those without knowing remote vs in-person, India vs abroad
    return on


def active_count(prefs: dict) -> int:
    p = merge(prefs)
    return sum(1 for k, v in p.items() if k not in ("sort", "strict", "hide_removed") and v != DEFAULTS[k])


def _words(s: str) -> list[str]:
    return [w.strip().lower() for w in (s or "").split(",") if w.strip()]


def passes(item: dict, prefs: dict, *, applied: set[int] = frozenset(), fit: int | None = None,
           today: date | None = None) -> bool:
    """Plain filters on one stored listing (dict with facts, status, first_seen...)."""
    p = merge(prefs)
    f = item["facts"]
    mode = f["location"]["mode"]
    if p["work_mode"] == "in_person" and mode not in ("onsite", "hybrid"):
        return False
    if p["work_mode"] in ("remote", "onsite", "hybrid") and mode != p["work_mode"]:
        return False
    if p["role_type"] != "any" and f["role_type"] != p["role_type"]:
        return False
    country = f["location"].get("country")
    remote_ok = f["location"].get("remote_allowed") or []
    in_india = country == "IN" or (mode == "remote" and ("IN" in remote_ok or "*" in remote_ok))
    if p["country"] == "india" and not in_india:
        return False
    if p["country"] == "outside_india" and (country in (None, "IN") or mode == "remote"):
        return False
    if p["source_types"] and item.get("source_type") not in p["source_types"]:
        return False
    today = today or date.today()
    dl = item.get("deadline")
    if p["hide_no_deadline"] and not dl:
        return False
    if p["deadline_within_days"] and dl and not (
            today <= date.fromisoformat(dl) <= today + timedelta(days=p["deadline_within_days"])):
        return False                                     # "closes within N days" never includes closed postings
    published = source_date(f.get("published_at"))
    opened = source_date(f.get("opens_at"))
    if p["posted_within_days"] and (not published or not today - timedelta(days=p["posted_within_days"] - 1) <= published <= today):
        return False
    if p["opening"] != "any":
        if not opened or (opened > today) != (p["opening"] == "upcoming"):
            return False
    if p["open_only"] and opened and opened > today:
        return False
    company = (item.get("company") or "").lower()
    inc, exc = _words(p["companies_include"]), _words(p["companies_exclude"])
    if inc and not any(w in company for w in inc):
        return False
    if exc and any(w in company for w in exc):
        return False
    title = (item.get("title") or "").lower()
    if (t := _words(p["title_any"])) and not any(re.search(r"\b" + re.escape(w), title) for w in t):
        return False
    blob = f"{title} {(item.get('text') or '').lower()}"
    if p["schedule"] in ("full_time", "part_time"):
        schedule = p["schedule"].split("_")[0]
        if not re.search(rf"\b{schedule}[- ]time\b", blob):
            return False
    duration = p["duration_months"]
    if type(duration) is int and duration > 0 and not re.search(rf"\b{duration}[- ]months?\b", blob):
        return False
    if (x := _words(p["exclude_words"])) and any(re.search(r"\b" + re.escape(w) + r"\b", blob) for w in x):
        return False
    if p["min_fit"] and fit is not None and fit < p["min_fit"]:
        return False
    if p["hide_applied"] and item["id"] in applied:
        return False
    if p["hide_removed"] and item.get("gone_at"):
        return False
    return True


def source_date(value):
    try:
        return date.fromisoformat(value[:10]) if value else None
    except (TypeError, ValueError):
        return None


def sort_key(sort: str, fits: dict[int, int | None]):
    def newest(item):
        f = item["facts"]
        published = source_date(f.get("published_at")) or source_date(f.get("opens_at"))
        return -published.toordinal() if published else 0

    return {
        "relevance": lambda it: it.get("score", 0),
        "stipend": lambda it: -(it.get("pay_monthly_inr") or -1),
        "deadline": lambda it: it.get("deadline") or "9999-12-31",
        "newest": newest,
        "duration": lambda it: ((it.get("facts") or {}).get("duration") or {}).get("months") or 99,   # shortest first
        "fit": lambda it: -(fits.get(it["id"]) if fits.get(it["id"]) is not None else -1),
    }[sort if sort in SORTS else "relevance"]
