"""Filters you choose. Nothing is applied unless you turn it on.

Two kinds:
- Rule filters map onto the per-listing checks in rules.py (pay, campus, India, start date, visa, open, batch).
  The checks are always computed and shown on the listing; a filter decides whether a failed check hides it.
  An active filter that the posting can't answer ("pay not stated") puts it under "To verify", or hides it in
  strict mode.
- Plain filters narrow or sort the list: work mode, role, country, source type, deadline window, posted within,
  companies, words, fit score, already applied.

Preferences are saved in the local database (settings "filters"), so search, the Inbox, saved searches and agent
ingest all use the same ones.
"""
from __future__ import annotations

import re
from . import fields as fieldmap, places
from datetime import date, timedelta

from .facts import next_summer

DEFAULTS: dict = {
    # rule filters (all off: "remove hard rules")
    "paid_only": False, "off_campus": False, "min_stipend_engineering": 0, "min_stipend_research": 0,
    "pay_stated_only": False, "remote_india": False, "summer_year": 0, "visa_if_overseas": False,
    "open_only": False, "my_batch": False, "strict": False,
    # plain filters
    "work_mode": "any",            # any | remote | onsite | hybrid | in_person
    "countries": [],               # ISO codes; any of them
    "places": [],                  # "City|CC"; a city refines only its own country
    "opens_within_days": 0,        # applications open in the next N days
    "role_type": "any",            # any | engineering | research
    "fields": [],                  # field ids (app/fields.py); any of them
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
    "sort": "relevance",           # relevance | stipend | deadline | newest | duration | opening | fit
}
SOURCE_TYPES = ("direct", "ats", "university", "aggregator")
SORTS = ("relevance", "stipend", "deadline", "newest", "duration", "opening", "fit")

# rule filter -> the check(s) in rules.py it turns on
RULE_OF = {"paid_only": ["Paid"], "off_campus": ["Off-campus"], "remote_india": ["Work from India"],
           "summer_year": ["Summer start"], "visa_if_overseas": ["Visa / work permit"], "open_only": ["Open"],
           "my_batch": ["Eligible batch"]}


CHOICES = {"work_mode": {"remote", "onsite", "hybrid", "in_person"}, "role_type": {"engineering", "research"}}


def merge(prefs: dict | None) -> dict:
    """Known keys with the right type only: a client can't crash a search with {"min_fit": "x"}."""
    out = dict(DEFAULTS)
    prefs = dict(prefs or {})
    if prefs.pop("summer_2027", None) is True and not prefs.get("summer_year"):      # preferences saved earlier
        prefs["summer_year"] = next_summer()
    for k, v in prefs.items():
        if k not in DEFAULTS:
            continue
        if k in CHOICES and isinstance(v, (list, str)):          # one value, or several ("remote" or "hybrid")
            picked = [x for x in ([v] if isinstance(v, str) else v) if x in CHOICES[k]]
            out[k] = "any" if not picked else picked[0] if len(picked) == 1 else sorted(set(picked))
            continue
        d = DEFAULTS[k]
        if isinstance(d, bool):
            ok = isinstance(v, bool)
        elif isinstance(d, int):
            ok = isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10_000_000
        elif isinstance(d, list):
            ok = isinstance(v, list) and len(v) <= 60 and all(isinstance(x, str) and len(x) <= 60 for x in v)
        else:
            ok = isinstance(v, str) and len(v) <= 500
        if ok:
            out[k] = v
    if out["country"] == "india" and not out["countries"] and not out["places"]:    # saved before the country list
        out["countries"], out["country"] = ["IN"], "any"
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


MODE_NAME = {"remote": "Remote", "onsite": "On-site", "hybrid": "Hybrid", "in_person": "In-person"}


def chosen(value) -> set[str]:
    """A work-mode or role choice as a set: "any" (or nothing) is the empty set; one value or several."""
    vals = value if isinstance(value, (list, tuple, set)) else [value]
    return {v for v in vals if isinstance(v, str) and v and v != "any"}


EU = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
      "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}


def countries_of(f: dict) -> list[str]:
    loc = f["location"]
    return loc.get("countries") or ([loc["country"]] if loc.get("country") else [])


def _location(f: dict, countries: list[str], chosen_places: list[str]) -> tuple[str, str] | None:
    """The two-level location choice: any chosen country; a chosen city narrows only its own country. A remote role
    counts for a country it allows (cities don't narrow it: it can be done from any of them). Returns None (passes),
    ("fail", why) or ("unknown", why)."""
    loc = f["location"]
    narrowed: dict[str, set] = {}
    for key in chosen_places:
        city, _, code = key.partition("|")
        narrowed.setdefault(code, set()).add(city.lower())
    wanted = set(countries) | set(narrowed)
    wanted_names = ", ".join(sorted(places.name_of(c) for c in wanted))
    here = countries_of(f)
    if loc["mode"] == "remote":
        whole = set(countries) - set(narrowed)          # countries picked without narrowing them to cities
        if not whole:
            return "fail", "Remote role; you picked cities. Pick the country itself to include remote roles."
        allowed = set(loc.get("remote_allowed") or [])
        if "*" in allowed or (allowed | set(here)) & whole or ("EU" in allowed and whole & EU):
            return None
        names = ", ".join(sorted(places.name_of(c) for c in whole))
        if not allowed and not here:
            return "unknown", f"Which countries this remote role allows is not stated (you chose {names})"
        return "fail", f"Remote, but not open to {names}."
    if not here:
        return "unknown", f"Country not stated (you chose {wanted_names})"
    cities = loc.get("places") or []
    if any(c in countries and c not in narrowed for c in here):
        return None
    if any(p["city"].lower() in narrowed.get(p["country"], ()) for p in cities):
        return None
    if any(c in narrowed and not any(p["country"] == c for p in cities) for c in here):
        return "unknown", "City not stated"
    where = ", ".join([p["city"] for p in cities] or [places.name_of(c) for c in here])
    return "fail", f"In {where}, not a place you chose."


def facets(entries, prefs: dict, today: date | None = None) -> dict:
    """For each option, how many postings pass everything except that option's own group: what picking it would
    show. `entries` are (item, rejected_by_a_rule)."""
    groups = {"work_mode": {"Work mode"}, "role_type": {"Role"}, "location": {"Location"}, "fields": {"Field"}}
    modes, roles, nations, cities, worldwide, kinds = {}, {}, {}, {}, 0, {}
    for item, rule_rejected in entries:
        if rule_rejected:
            continue
        failed = {x["rule"] for x in classify(item, prefs, today=today)[0]}
        f = item["facts"]
        mode = f["location"]["mode"]
        if failed <= groups["work_mode"] and mode:
            modes[mode] = modes.get(mode, 0) + 1
        if failed <= groups["role_type"]:
            roles[f["role_type"]] = roles.get(f["role_type"], 0) + 1
        if failed <= groups["fields"]:
            for k in fieldmap.of_item(item):
                kinds[k] = kinds.get(k, 0) + 1
        if failed <= groups["location"]:
            allowed = set(f["location"].get("remote_allowed") or []) if mode == "remote" else set()
            if "*" in allowed:
                worldwide += 1
            for code in (set(countries_of(f)) | allowed) - {"*", "EU"}:
                nations[code] = nations.get(code, 0) + 1
            for p in (f["location"].get("places") or []) if mode != "remote" else []:
                key = f"{p['city']}|{p['country']}"
                cities[key] = cities.get(key, 0) + 1
    return {"work_mode": modes, "role_type": roles,
            "fields": sorted(({"id": k, "name": fieldmap.LABEL[k], "n": kinds.get(k, 0)} for k in fieldmap.IDS
                              if kinds.get(k) or k in (prefs.get("fields") or [])),
                             key=lambda x: (x["id"] == "other", -x["n"])),      # most postings first, Other last
            "countries": [{"code": c, "name": places.name_of(c), "n": n + worldwide}
                          for c, n in sorted(nations.items(), key=lambda x: (-x[1], x[0]))],
            "places": [{"key": k, "city": k.split("|")[0], "country": k.split("|")[1], "n": n}
                       for k, n in sorted(cities.items(), key=lambda x: (-x[1], x[0]))]}


def classify(item: dict, prefs: dict, *, applied: set[int] = frozenset(), fit: int | None = None,
             today: date | None = None) -> tuple[list[dict], list[dict]]:
    """Every active plain filter against one listing: (fails, unknowns), each a list of
    {"rule", "result", "detail"}. A fail means the posting states something the filter excludes; an unknown means
    the posting doesn't say, so it belongs under To verify, never silently in Matches or silently dropped.
    Disclosure rules ("Hide postings with no deadline") fail on a missing value by design."""
    p = merge(prefs)
    f = item["facts"]
    fails, unknown = [], []
    def fail(rule, detail):
        fails.append({"rule": rule, "result": "fail", "detail": detail, "active": True})
    def unsure(rule, detail):
        unknown.append({"rule": rule, "result": "unknown", "detail": detail, "active": True})
    mode = f["location"]["mode"]
    modes = chosen(p["work_mode"])
    if modes:
        names = " or ".join(MODE_NAME.get(m, m) for m in sorted(modes))
        ok = {mode} & modes or (mode in ("onsite", "hybrid") and "in_person" in modes)
        if not mode:
            unsure("Work mode", f"{names} work mode unconfirmed")
        elif not ok:
            fail("Work mode", f"{MODE_NAME.get(mode, mode)}, not {names.lower()}.")
    roles = chosen(p["role_type"])
    if roles and f["role_type"] not in roles:
        fail("Role", f"{f['role_type'].title()} role, not {' or '.join(sorted(roles))}.")
    wanted_fields = [k for k in p["fields"] if k in fieldmap.LABEL]
    if wanted_fields and not set(fieldmap.of_item(item)) & set(wanted_fields):
        fail("Field", f"{fieldmap.LABEL[fieldmap.of_item(item)[0]]}, not "
                      f"{' or '.join(fieldmap.LABEL[k].lower() for k in wanted_fields)}.")
    country = f["location"].get("country")
    remote_ok = f["location"].get("remote_allowed") or []
    countries = countries_of(f)
    in_india = ("IN" in countries and mode != "remote") or (mode == "remote" and ("IN" in remote_ok or "*" in remote_ok))
    if p["countries"] or p["places"]:
        found = _location(f, p["countries"], p["places"])
        if found:
            (fail if found[0] == "fail" else unsure)("Location", found[1])
    if p["country"] == "india" and not in_india:
        if not countries and mode != "remote":
            unsure("Where", "Country not stated")
        else:
            fail("Where", "Not in India.")
    if p["country"] == "outside_india":
        if mode == "remote" or country == "IN":
            fail("Where", "In India or remote, not abroad.")
        elif country is None:
            unsure("Where", "Country not stated")
    if p["source_types"] and item.get("source_type") not in p["source_types"]:
        fail("Source", "Not one of the sources you picked.")
    today = today or date.today()
    dl = item.get("deadline")
    if p["hide_no_deadline"] and not dl:
        fail("Deadline", "No deadline listed.")
    if p["deadline_within_days"]:
        if not dl:
            unsure("Deadline", "Deadline not stated")
        elif not today <= date.fromisoformat(dl) <= today + timedelta(days=p["deadline_within_days"]):
            fail("Deadline", "Closed." if date.fromisoformat(dl) < today
                 else f"Closes after {p['deadline_within_days']} days.")      # never includes closed postings
    published = source_date(f.get("published_at"))
    opened = source_date(f.get("opens_at"))
    if p["posted_within_days"]:
        if not published:
            unsure("Date posted", "Posting date not stated")
        elif not today - timedelta(days=p["posted_within_days"] - 1) <= published <= today:
            fail("Date posted", f"Posted more than {p['posted_within_days']} days ago.")
    if p["opening"] != "any":
        if not opened:
            unsure("Opening", "Opening date not stated")
        elif (opened > today) != (p["opening"] == "upcoming"):
            fail("Opening", "Opens later." if opened > today else "Already open.")
    if p["opens_within_days"]:
        if not opened:
            unsure("Opening", "Opening date not stated")
        elif not today < opened <= today + timedelta(days=p["opens_within_days"]):
            fail("Opening", "Already open." if opened <= today else f"Opens after {p['opens_within_days']} days.")
    if p["open_only"] and opened and opened > today:
        fail("Still open", "Applications haven't opened yet.")
    company = (item.get("company") or "").lower()
    inc, exc = _words(p["companies_include"]), _words(p["companies_exclude"])
    if inc and not any(w in company for w in inc):
        fail("Companies", "Not one of the companies you named.")
    if exc and any(w in company for w in exc):
        fail("Companies", "A company you chose to skip.")
    title = (item.get("title") or "").lower()
    if (t := _words(p["title_any"])) and not any(re.search(r"\b" + re.escape(w), title) for w in t):
        fail("Title", "Title has none of your words.")
    blob = f"{title} {(item.get('text') or '').lower()}"
    if p["schedule"] in ("full_time", "part_time"):
        want = p["schedule"].split("_")[0]
        other = "part" if want == "full" else "full"
        if re.search(rf"\b{want}[- ]time\b", blob):
            pass
        elif re.search(rf"\b{other}[- ]time\b", blob):
            fail("Schedule", f"{other.title()}-time.")
        else:
            unsure("Schedule", "Schedule not stated")
    duration = p["duration_months"]
    if type(duration) is int and duration > 0:
        stated = (f.get("duration") or {}).get("months")
        if re.search(rf"\b{duration}[- ]months?\b", blob) or (stated and abs(stated - duration) < 0.5):
            pass
        elif stated:
            fail("Duration", f"About {stated:g} months.")
        else:
            unsure("Duration", "Duration not stated")
    if (x := _words(p["exclude_words"])) and any(re.search(r"\b" + re.escape(w) + r"\b", blob) for w in x):
        fail("Words", "Mentions a word you chose to skip.")
    if p["min_fit"] and fit is not None and fit < p["min_fit"]:
        fail("Résumé fit", f"Fit {fit}, below {p['min_fit']}.")
    if p["hide_applied"] and item["id"] in applied:
        fail("Applied", "You applied already.")
    if p["hide_removed"] and item.get("gone_at"):
        fail("Taken down", "Its job board no longer lists it.")
    return fails, unknown


def passes(item: dict, prefs: dict, *, applied: set[int] = frozenset(), fit: int | None = None,
           today: date | None = None) -> bool:
    """No active plain filter fails (a filter the posting can't answer is not a failure: see classify)."""
    return not classify(item, prefs, applied=applied, fit=fit, today=today)[0]


def settle(ev: dict, fails: list[dict], unknowns: list[dict], strict: bool) -> dict:
    """Fold plain-filter results into a rules evaluation: one status for counts, tabs and cards alike."""
    ev = ev | {"checks": list(ev["checks"]) + fails + unknowns}
    if fails or ev["status"] == "rejected":
        ev["status"] = "rejected"
    elif unknowns:
        ev["status"] = "rejected" if strict else "needs_verification"
    return ev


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
        "stipend": lambda it: (it.get("pay_monthly_inr") is None, -(it.get("pay_monthly_inr") or 0)),
        "deadline": lambda it: (not it.get("deadline"), (it.get("deadline") or "") < date.today().isoformat(),
                                it.get("deadline") or ""),
        "opening": lambda it: ((0, it["facts"]["opens_at"]) if (it["facts"].get("opens_at") or "") > date.today().isoformat()
                               else (1, "") if it["facts"].get("opens_at") else (2, "")),
        "newest": newest,
        "duration": lambda it: ((((it.get("facts") or {}).get("duration") or {}).get("months") is None),
                                (((it.get("facts") or {}).get("duration") or {}).get("months") or 0)),   # shortest first
        "fit": lambda it: -(fits.get(it["id"]) if fits.get(it["id"]) is not None else -1),
    }[sort if sort in SORTS else "relevance"]
