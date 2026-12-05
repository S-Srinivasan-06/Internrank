"""Extract eligibility facts from posting text.

Everything returned here is evidence-backed: each fact keeps the phrase it came from. When the text
does not say something, the fact is None (unknown), never a guess. Live search snippets usually leave
most facts unknown, which is why they land in "Needs verification".
"""
import re
from datetime import date, timedelta

from . import config, places

CUR = [  # (regex, code)
    (r"₹|\bINR\b|\bRs\.?(?=\s?\d)", "INR"), (r"US\$|\bUSD\b|\$", "USD"), (r"€|\bEUR\b", "EUR"),
    (r"£|\bGBP\b", "GBP"), (r"\bCHF\b", "CHF"), (r"\bSGD\b|S\$", "SGD"), (r"\bCAD\b|C\$", "CAD"),
    (r"\bAUD\b|A\$", "AUD"),
]
NUM = r"(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*([kK]|\s?lakh|\s?LPA)?"
PERIODS = [
    (r"per\s+month|/\s?month|/\s?mo\b|a\s+month|monthly|p\.?m\.?\b|/month", "month"),
    (r"per\s+hour|/\s?h(?:ou)?r\b|an\s+hour|hourly", "hour"),
    (r"per\s+week|/\s?week|weekly", "week"),
    (r"per\s+(?:year|annum)|/\s?y(?:ea)?r\b|annually|a\s+year|\bLPA\b|p\.?a\.?\b", "year"),
    (r"\btotal\b|for\s+the\s+(?:whole|entire)\s+(?:programme|program|internship|fellowship)", "total"),
]
MONTH_HOURS, WEEKS_PER_MONTH = 160, 4.33


def _num(s: str, unit: str | None) -> float:
    s = s.strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):        # European thousands: "5.000" is five thousand
        s = s.replace(".", "")
    v = float(s.replace(",", ""))
    u = (unit or "").strip().lower()
    if u == "k":
        v *= 1_000
    elif u in ("lakh", "lpa"):
        v *= 100_000
    return v


def parse_pay(text: str) -> dict:
    t = " ".join(text.split())
    low = t.lower()
    if re.search(r"\bunpaid\b|no\s+stipend|without\s+stipend|\bvolunteer\b", low):
        return {"status": "unpaid", "monthly_inr": None, "evidence": _snip(t, r"unpaid|no stipend|without stipend|volunteer")}
    for cur_re, code in CUR:
        for m in re.finditer(rf"(up\s*to\s*)?(?:{cur_re})\s?{NUM}(?:\s*(?:-|–|to)\s*(?:{cur_re})?\s?{NUM})?", t, re.I):
            upto = bool(m.group(1))
            lo = _num(m.group(2), m.group(3))
            hi = _num(m.group(4), m.group(5)) if m.group(4) else None
            if hi is not None and m.group(5) is None and m.group(3):
                hi = _num(m.group(4), m.group(3))  # "₹40k-60k" style: unit written once
            tail = t[m.end(): m.end() + 40]
            unit_lpa = (m.group(3) or "").strip().upper() == "LPA"
            period = "year" if unit_lpa else None
            for p_re, p in PERIODS:
                if period is None and re.search(p_re, tail, re.I):
                    period = p
            months = None
            if period == "total":
                dm = re.search(r"(\d+|two|three|four|six)[\s-]+months?", low)
                words = {"two": 2, "three": 3, "four": 4, "six": 6}
                if dm:
                    months = int(words.get(dm.group(1), dm.group(1)))
            evidence = _clip(t, m.start(), m.end() + 30)
            if upto and hi is None:
                # "up to X": X is a ceiling, the guaranteed amount is unknown.
                return {"status": "upto_only", "monthly_inr": None, "ceiling": lo, "currency": code,
                        "period": period, "evidence": evidence}
            if period is None:
                # "the hourly base pay rate stated below ... $46 — $46 USD": the period is stated once, elsewhere
                period = _posting_wide_period(t)
                if period:
                    evidence = f"{evidence} (posting says pay is {'hourly' if period == 'hour' else period + 'ly'})"
            if period is None or (period == "total" and not months):
                return {"status": "unclear_period", "monthly_inr": None, "currency": code, "min": lo,
                        "evidence": evidence}
            monthly = {"month": lo, "hour": lo * MONTH_HOURS, "week": lo * WEEKS_PER_MONTH,
                       "year": lo / 12, "total": lo / months if months else None}[period]
            return {"status": "known", "monthly_inr": round(monthly * config.INR_PER[code]),
                    "min": lo, "max": hi, "currency": code, "period": period, "months": months,
                    "evidence": evidence}
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:LPA|lakhs? per annum)", t, re.I)
    if m:
        lo = float(m.group(1)) * 100_000
        return {"status": "known", "monthly_inr": round(lo / 12), "min": lo, "max": None, "currency": "INR",
                "period": "year", "months": None, "evidence": _clip(t, m.start(), m.end() + 10)}
    if re.search(r"\bpaid\b|stipend", low):
        return {"status": "paid_amount_unknown", "monthly_inr": None, "evidence": _snip(t, r"paid|stipend")}
    return {"status": "unknown", "monthly_inr": None, "evidence": None}


COUNTRY_WORDS = {"IE": "ireland|dublin", 
    "IN": r"india|bengaluru|bangalore|mumbai|hyderabad|pune|delhi|gurugram|gurgaon|noida|chennai|kolkata|ahmedabad",
    "US": r"united states|\busa\b|\bu\.s\.?\b|\bus\b(?!\s*\$)|new york|san francisco|seattle|boston|california|texas",
    "CH": r"switzerland|zurich|zürich|geneva|lausanne",
    "GB": r"united kingdom|\buk\b|london|cambridge|oxford|edinburgh",
    "SG": r"singapore", "DE": r"germany|berlin|munich|münchen", "CA": r"canada|toronto|vancouver",
}


def parse_location(text: str) -> dict:
    low = " ".join(text.split()).lower()
    mode = None
    if re.search(r"\bhybrid\b", low):
        mode = "hybrid"
    elif re.search(r"\bremote\b|work from home|\bwfh\b", low):
        mode = "remote"
    elif re.search(r"on-?site|in-?office|in person|in-person|relocat", low):
        mode = "onsite"
    allowed, ev = None, None
    m = re.search(r"(us|u\.s\.|united states)[\s-]*(only|based only|residents only)|must (be|reside)\s+(based|located|living)?\s*in the (us|united states)|authori[sz]ed to work in the (us|united states)", low)
    if m:
        allowed, ev = ["US"], m.group(0)
    m2 = re.search(r"(anywhere in|from anywhere in|remote[^.]{0,20}|open to candidates[^.]{0,20})\s*india|india[\s-]*(only|based)", low)
    if m2 and not allowed:
        allowed, ev = ["IN"], m2.group(0)
    m3 = re.search(r"(work from )?anywhere in the world|worldwide|globally remote|any country", low)
    if m3 and not allowed:
        allowed, ev = ["*"], m3.group(0)
    m4 = re.search(r"(eu|europe|european)[\s-]*(only|residents only|time ?zones? only)", low)
    if m4 and not allowed:
        allowed, ev = ["EU"], m4.group(0)
    country = None
    for code, pat in COUNTRY_WORDS.items():
        if re.search(pat, low):
            country = code
            break
    return {"mode": mode, "remote_allowed": allowed, "country": country, "evidence": ev,
            "countries": [country] if country else [], "places": []}


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def next_summer(today: date | None = None) -> int:
    """The coming summer: this year until the end of May, otherwise next year."""
    today = today or date.today()
    return today.year if today.month <= 5 else today.year + 1


def year_options(today: date | None = None, ahead: int = 3) -> list[int]:
    """Years a student can pick: the current year and the next three."""
    year = (today or date.today()).year
    return list(range(year, year + ahead + 1))


SUMMER = re.compile(r"summer\s*(?:of\s*)?(20\d\d)|\b(20\d\d)\s+summer\b|summer\s+intern(?:ship)?\s*[-,(]*\s*(20\d\d)")


def starts_summer(start: dict, year: int):
    """True / False / None (not stated): does the posting start in the summer of `year`?"""
    if "summer_years" not in start:                       # facts stored before years were general
        return start.get("summer_2027") if year == 2027 else None
    return None if start["summer_years"] is None else year in start["summer_years"]


def parse_start(text: str) -> dict:
    """summer_years: the summers the posting starts in, [] if it clearly starts some other time, None if not stated."""
    low = " ".join(text.split()).lower()
    years = sorted({int(y) for m in SUMMER.finditer(low) for y in m.groups() if y})
    if years:
        return {"summer_years": years, "evidence": _snip(text, SUMMER.pattern)}
    m = re.search(r"(?:start|begin|from|joining|programme|program|internship)[^.]{0,40}?\b(\d{1,2}\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})", low)
    if m:
        mon, yr = MONTHS[m.group(2)], int(m.group(3))
        return {"summer_years": [yr] if 5 <= mon <= 8 else [], "evidence": m.group(0)}
    other = re.search(r"\b(?:start(?:s|ing)?|begin(?:s|ning)?)\s+(?:in\s+)?(?:january|february|march|september|october|november|december)\b", low)
    if other:
        return {"summer_years": [], "evidence": other.group(0)}
    if re.search(r"immediate(?:ly)?\s+(?:start|joiner|joining)|start\s+(?:immediately|asap)|asap|start now", low):
        return {"summer_years": [], "evidence": _snip(text, r"immediate|asap|start now")}
    return {"summer_years": None, "evidence": None}


def parse_visa(text: str) -> dict:
    low = " ".join(text.split()).lower()
    neg = re.search(r"no visa sponsorship|not (?:able|eligible) to sponsor|unable to sponsor|cannot sponsor|does not sponsor|sponsorship (?:is )?not available|must (?:already )?(?:have|hold) (?:existing )?(?:work authori[sz]ation|right to work)|must (?:already )?be (?:legally )?authori[sz]ed to work in", low)
    if neg:
        return {"support": False, "evidence": neg.group(0)}
    pos = re.search(r"visa (?:sponsorship|support)[^.]{0,20}(?:available|provided|offered)|we (?:will )?sponsor|visa (?:costs?|fees?)[^.]{0,30}covered|travel and visa|work permit[^.]{0,30}(?:provided|supported|arranged)|relocation and visa support", low)
    if pos:
        return {"support": True, "evidence": pos.group(0)}
    return {"support": None, "evidence": None}


def _parse_date(s: str, today: date) -> date | None:
    s = s.lower().strip()
    m = re.search(r"(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*(\d{4})?", s) or \
        re.search(r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:,\s*(\d{4}))?", s)
    if not m:
        m2 = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        return date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3))) if m2 else None
    g = m.groups()
    if g[0].isdigit():
        day, mon, yr = int(g[0]), MONTHS[g[1][:3]], g[2]
    else:
        mon, day, yr = MONTHS[g[0][:3]], int(g[1]), g[2]
    if yr:
        return date(int(yr), mon, day)
    d = date(today.year, mon, day)
    return d if d >= today - timedelta(days=1) else date(today.year + 1, mon, day)


def parse_opening(text: str, today: date) -> dict:
    low = " ".join(text.split()).lower()
    closed = re.search(r"no longer accepting|applications? (?:are |have )?closed|position (?:has been )?filled|this job (?:has )?expired", low)
    if closed:
        return {"open": False, "deadline": None, "evidence": closed.group(0)}
    m = re.search(r"(?:apply by|deadline|applications? close[sd]?(?: on)?|apply before|last date)[:\s]+([^.;\n]{3,40})", low)
    if m:
        d = _parse_date(m.group(1), today)
        if d:
            return {"open": d >= today, "deadline": d.isoformat(), "evidence": m.group(0)}
    return {"open": None, "deadline": None, "evidence": None}


def role_type(title: str, text: str = "") -> str:
    blob = f"{title} {text[:200]}".lower()
    if re.search(r"research|fellowship|\blab\b|scientist|\bra\b|reproduc", title.lower()):
        return "research"
    if re.search(r"research (?:intern|assistant|fellow)", blob):
        return "research"
    return "engineering"


def campus_flags(text: str) -> dict:
    low = text.lower()
    on = re.search(r"on-campus|(?:current|enrolled) students of [a-z .]+ only|internal (?:candidates|students) only|open only to [a-z ]+ university students", low)
    return {"on_campus": bool(on), "evidence": on.group(0) if on else None}


def listing_dates(text: str) -> dict:
    """Only recognize explicitly labeled dates with a year."""
    dates = {}
    fields = {
        "published_at": r"(?:date posted|posted(?: on)?|published(?: on)?)",
        "opens_at": r"(?:applications? (?:open|opens|begin)(?: on)?|opening date)",
    }
    for key, label in fields.items():
        match = re.search(rf"\b{label}[: \t]+(\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}} [A-Za-z]+ \d{{4}}|[A-Za-z]+ \d{{1,2}},? \d{{4}})", text, re.I)
        if not match:
            continue
        try:
            value = _parse_date(match[1], date(2000, 1, 1))
        except ValueError:
            continue
        if value:
            dates[key] = value.isoformat()
    return dates


# each needs a pay word next to it: "annual leave" or "monthly meetups" say nothing about pay
_PAY = r"(?:base\s+)?(?:pay|salary|rate|stipend|wage|compensation)"
_PERIOD_WORDS = {"hour": rf"\bhourly\s+{_PAY}|\bper hour\b|/\s?h(?:ou)?r\b|\ban hour\b",
                 "year": rf"\b(?:annual|yearly)\s+{_PAY}|\bper (?:year|annum)\b|/\s?yr\b",
                 "month": rf"\bmonthly\s+{_PAY}|\bper month\b|/\s?month\b"}


def _posting_wide_period(text: str) -> str | None:
    """The pay period when the posting names exactly one kind of period anywhere (else None: still unclear)."""
    found = {p for p, rx in _PERIOD_WORDS.items() if re.search(rx, text, re.I)}
    return found.pop() if len(found) == 1 else None


_NUMWORD = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10, "twelve": 12,
            "sixteen": 16, "twenty": 20}
_DUR = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|eight|ten|twelve|sixteen|twenty)"
                  r"(?:\s*(?:-|–|—|to)\s*(\d{1,2}))?\+?[\s-]*(months?|weeks?)\b", re.I)
_DUR_CONTEXT = re.compile(r"intern|co-?op|program|programme|duration|term|placement|fellowship|apprentice|tenure", re.I)
_DUR_NOT = re.compile(r"^\s*(?:of\s+(?:\w+\s+){0,2}experience|experience|notice|ago|old|in advance|prior|before)", re.I)


def parse_duration(text: str) -> dict:
    """How long the role lasts, in months ("12-week internship", "3-6 months", "six month co-op"). A period that is
    experience asked for, notice or an age ("2+ years of experience", "posted 3 weeks ago") is not a duration."""
    for m in _DUR.finditer(text or ""):
        if _DUR_NOT.search(text[m.end():m.end() + 30]):
            continue
        around = text[max(0, m.start() - 70):m.end() + 50]
        if not _DUR_CONTEXT.search(around):
            continue
        lo = int(_NUMWORD.get(m.group(1).lower(), m.group(1)))
        hi = int(m.group(2)) if m.group(2) else lo
        per = 1 / 4.33 if m.group(3).lower().startswith("week") else 1
        if not 0 < lo <= hi or hi * per > 24:
            continue
        return {"months": round(lo * per, 1), "max_months": round(hi * per, 1), "evidence": m.group(0)}
    return {"months": None, "max_months": None, "evidence": None}


def extract(title: str, text: str, today: date) -> dict:
    blob = f"{title}. {text}"
    # a summer named in the title is the role's own; years elsewhere in the body don't widen it
    start = parse_start(title) if SUMMER.search(title.lower()) else parse_start(blob)
    return {**listing_dates(text), "pay": parse_pay(blob), "location": parse_location(blob), "start": start,
            "visa": parse_visa(blob), "opening": parse_opening(blob, today),
            "role_type": role_type(title, text), "campus": campus_flags(blob), "batch": batch_years(blob),
            "duration": parse_duration(blob)}


# a month or season before the year: "December 2027", "Spring 2028", "spring/summer 2028"
_SEASON = r"(?:spring|summer|fall|autumn|winter)"
_MONTH = r"(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
         rf"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?|{_SEASON}(?:/{_SEASON})*)\s+"
BATCH_PATTERNS = [
    re.compile(r"\b(20\d\d)\s*(?:/|,|&|and|or|to|[–—-])\s*(20\d\d)\s*(?:batch(?:es)?|graduates|grads|pass[- ]?outs?|passing out)\b", re.I),
    re.compile(r"\b(20\d\d)\s*(?:batch(?:es)?|graduates|grads|pass[- ]?outs?|passing out)\b", re.I),
    re.compile(r"\b(?:batch|class)\s+of\s+(20\d\d)(?:\s*(?:/|,|&|and|or|[–—-])\s*(20\d\d))?", re.I),
    # "graduating in May 2027", "graduation between 2026 and 2028": the optional word must be a month, so
    # "Graduate Program 2027" or "graduate Summer 2027" is not read as a graduation year
    re.compile(rf"\bgraduat(?:ing|ion)\s+(?:in|by|between|year:?|date:?)?\s*(?:{_MONTH})?(20\d\d)"
               rf"(?:\s*(?:/|,|&|and|or|to|[–—-])\s*(?:{_MONTH})?(20\d\d))?", re.I),
]
# "2027 or later", "class of 2027 and beyond": an open-ended floor, not a list of years. No check for these.
OPEN_ENDED = re.compile(r"^\W{0,3}(?:or|and)\s+(?:later|after|beyond|above|onwards?)|^\s*(?:onwards?|\+)", re.I)
# "graduating in 2027 or before": a ceiling, so every earlier year counts too
OR_EARLIER = re.compile(r"^\W{0,3}(?:or|and)\s+(?:before|earlier|prior)", re.I)


def batch_years(text: str) -> dict:
    """Graduation years a posting is open to ("2026/2027 batch only", "graduating in 2027"). Empty if not stated."""
    years, evidence = set(), None
    for rx in BATCH_PATTERNS:
        for m in rx.finditer(text or ""):
            after = (text or "")[m.end(): m.end() + 20]
            if OPEN_ENDED.search(after):
                return {"years": [], "evidence": None, "open_ended": m.group(0)}
            ys = [int(g) for g in m.groups() if g]
            if OR_EARLIER.search(after) or re.search(r"\bgraduat\w*\s+by\b", m.group(0), re.I):
                ys = list(range(max(ys) - 6, max(ys) + 1))
            if len(ys) == 2 and 2 <= ys[1] - ys[0] <= 5 and re.search(r"[–—-]|\bto\b|between", m.group(0)):
                ys = list(range(ys[0], ys[1] + 1))        # "2025-2028 graduates" means every year in between
            years |= set(ys)
            evidence = evidence or m.group(0)
    return {"years": sorted(years), "evidence": evidence}


def _clip(t: str, start: int, end: int) -> str:
    """Evidence span widened/trimmed to whole words."""
    end = min(len(t), end)
    while start > 0 and t[start - 1].isalnum():
        start -= 1
    seg = t[start:end]
    if end < len(t) and " " in seg:
        seg = seg[: seg.rfind(" ")]
    return seg.strip(" ,;")


def _snip(text: str, pat: str, width: int = 40) -> str | None:
    m = re.search(pat, text, re.I)
    if not m:
        return None
    s = max(0, m.start() - width)
    s = text.find(" ", s) + 1 if s > 0 and " " in text[s:m.start()] else s
    return _clip(text, s, m.end() + width)


# ---------- structured fields from job-board APIs
# Values here come from the board's own fields (salary range, workplace type, country, deadline),
# so they replace whatever the text patterns guessed. Evidence names the field it came from.
PERIOD_MONTHLY = {"month": 1, "hour": 160, "week": 4.33, "day": 21.7, "year": 1 / 12}
COUNTRY_NAMES = {"india": "IN", "in": "IN", "ind": "IN", "united states": "US", "us": "US", "usa": "US",
                 "united kingdom": "GB", "gb": "GB", "uk": "GB", "switzerland": "CH", "ch": "CH",
                 "singapore": "SG", "sg": "SG", "germany": "DE", "de": "DE", "canada": "CA", "ca": "CA",
                 "france": "FR", "fr": "FR", "ireland": "IE", "ie": "IE", "netherlands": "NL", "nl": "NL",
                 "japan": "JP", "jp": "JP", "australia": "AU", "au": "AU", "spain": "ES", "es": "ES"}


def country_code(name: str | None) -> str | None:
    return COUNTRY_NAMES.get((name or "").strip().lower()) if name else None


def apply_structured(f: dict, s: dict | None, today: date) -> dict:
    """Merge board fields into extracted facts. Keys of s: pay {amount, currency, period, field},
    mode, country, remote_countries, deadline (ISO date), field names for evidence."""
    if not s:
        return f
    f = {k: (dict(v) if isinstance(v, dict) else v) for k, v in f.items()}
    p = s.get("pay")
    if p and p.get("amount") and p.get("currency") in config.INR_PER and p.get("period") in PERIOD_MONTHLY:
        monthly = round(p["amount"] * PERIOD_MONTHLY[p["period"]] * config.INR_PER[p["currency"]])
        f["pay"] = {"status": "known", "monthly_inr": monthly, "currency": p["currency"], "min": p["amount"],
                    "evidence": f"{p['field']}: {p['currency']} {p['amount']:,.0f} per {p['period']}", "structured": True}
    loc = f["location"]
    if s.get("locations"):
        named = places.parse(s["locations"])          # the board's own location field beats words in the body
        if named["countries"]:
            loc["countries"], loc["places"] = named["countries"], named["places"]
            if loc.get("country") not in named["countries"]:
                loc["country"] = named["countries"][0]
    if s.get("mode"):
        loc["mode"] = s["mode"]
    if s.get("country") and loc["mode"] != "remote":
        loc["country"] = s["country"]
        if not loc.get("countries"):
            loc["countries"] = [s["country"]]
    if loc["mode"] == "remote" and s.get("remote_countries") and loc.get("remote_allowed") is None:
        loc["remote_allowed"] = sorted(s["remote_countries"])
        loc["evidence"] = s.get("location_field")
    if s.get("deadline"):
        d = date.fromisoformat(s["deadline"][:10])
        f["opening"] = {"open": d >= today, "deadline": d.isoformat(), "evidence": f"{s.get('deadline_field')}: {d.isoformat()}"}
    f["location"] = loc
    return f
