"""What a card says about a posting: a line about the role, a line about the employer, the technologies and the degree
it names. All of it is read from the posting's own words; anything it doesn't say is left out, never guessed."""
from __future__ import annotations

import re

from . import resume

MAX_SKILLS, MAX_LINE = 8, 180

# in a résumé's skills list these are technologies; in a posting's prose they are mostly ordinary words
# ("Spring 2027", "the rest of the team", "excel at", "express interest") or a link the form asks for
AMBIGUOUS = {"rest", "restful", "spring", "express", "excel", "node", "oracle", "ts", "torch", "spark", "github",
             "claude", "gemini", "groq"}          # assistants a posting mentions, not an API it asks for
_SKILLS = [(alias, rx, canon) for (alias, _), (rx, canon) in zip(resume._ALIASES, resume._ALIAS_RE) if alias not in AMBIGUOUS]
_LANG = r"(?:Python|Java|C\+\+|Rust|TypeScript)"
_EXTRA = [(canon, re.compile(pattern)) for canon, pattern in (          # case matters for these
    ("Go", rf"{_LANG}\s*[,/]\s*(?:or\s+|and\s+)?Go\b(?![- ]to\b)|\bGo\s*[,/]\s*(?:or\s+|and\s+)?{_LANG}"),
    ("Excel", r"\bMicrosoft Excel\b|\bExcel\b(?=\s*[,/)])|(?<=[,/] )Excel\b"),
    ("MERN", r"\bMERN\b"), ("Swift", r"\bSwift\b(?!ly)"), ("MATLAB", r"\b(?:MATLAB|Matlab)\b"),
    ("Verilog", r"\b(?:System)?Verilog\b"), ("VHDL", r"\bVHDL\b"), ("CUDA", r"\bCUDA\b"), ("Figma", r"\bFigma\b"),
    ("SolidWorks", r"\bSolid[Ww]orks\b"), ("AutoCAD", r"\bAutoCAD\b"), ("Power BI", r"\bPower ?BI\b"),
    ("Salesforce", r"\bSalesforce\b"), ("SEO", r"\bSEO\b"))]

_DEGREES = [("B.Tech", re.compile(r"\b[Bb]\.?\s?[Tt]ech\b|\bB\.E\.(?!\w)")),
            ("Bachelor's", re.compile(r"\b(?i:bachelor)(?:'|’)?(?i:s)?\b|\bB\.S\.(?!\w)|\bB\.?Sc\b|\bBS/MS\b|\b(?:BS|BA) degree\b|\b(?i:undergraduate degree)\b")),
            ("M.Tech", re.compile(r"\b[Mm]\.?\s?[Tt]ech\b")),
            ("Master's", re.compile(r"\b(?i:master(?:'|’)s)\b|\b(?i:masters? (?:degree|of|student|program))\b|\bM\.S\.(?!\w)|\bM\.?Sc\b|\b(?:MS|BS)/(?:MS|PhD)\b|\bMS degree\b")),
            ("PhD", re.compile(r"\b[Pp]h\.?\s?[Dd]\b|\b(?i:doctoral|doctorate)\b")),
            ("MBA", re.compile(r"\bMBA\b"))]

_HEADINGS = [("required", r"requirement|qualification|what you(?:'|’)?ll need|what you need|who you are|looking for|you have\b|"
                          r"your skills|skills (?:and|&|you)|must[- ]haves?|about you\b|your profile|what you(?:'|’)?ll bring|what you bring"),
             ("role", r"about the (?:\w+ \+ )?(?:role|team|internship|job|position|opportunity)|^the role\b|^(?:your )?role\b|"
                      r"what you(?:'|’)?ll (?:do|be doing|work on)|what you will (?:do|be doing)|responsibilit|your mission|"
                      r"job description|the opportunity|your tasks"),
             ("company", r"^about (?:us|the company)\b|who we are|our mission|our story|company (?:overview|description)"),
             ("other", r"benefit|perks|what we offer|compensation|equal opportunit|privacy|how to apply|why join|"
                       r"interview process|hiring process")]
_META = re.compile(r"^(?:location|locations|employment type|workplace(?: type)?|compensation|apply by|team|department|"
                   r"date posted|posted|duration|start date|salary|stipend)\s*:", re.I)


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def sections(text: str, company: str = "") -> list[tuple[str, str]]:
    """(kind, line) for every line of prose; kind comes from the heading above it ("intro" before the first)."""
    kind, out, own = "intro", [], _plain(company)
    for raw in (text or "").replace("\xa0", " ").split("\n"):
        line = " ".join(raw.split())
        if not line:
            continue
        head = line.rstrip(" :?").lower()
        if len(head) <= 60 and not line.endswith((".", ",", ";")):
            if own and head.startswith("about ") and _plain(head[6:]) and (_plain(head[6:]) in own or own in _plain(head[6:])):
                kind = "company"
                continue
            found = next((k for k, pattern in _HEADINGS if re.search(pattern, head)), None)
            if found:
                kind = found
                continue
        out.append((kind, line))
    return out


def posting_skills(text: str) -> list[str]:
    """Technologies named in posting text, in order of first appearance."""
    low, spans, found = (text or "").lower(), [], {}
    for alias, rx, canon in _SKILLS:                       # longest alias first, so "java" never claims "javascript"
        if alias not in low:
            continue
        for m in rx.finditer(text):
            if any(s <= m.start() < e or s < m.end() <= e for s, e in spans):
                continue
            spans.append((m.start(), m.end()))
            found[canon] = min(m.start(), found.get(canon, m.start()))
    for canon, rx in _EXTRA:
        m = rx.search(text or "")
        if m:
            found[canon] = min(m.start(), found.get(canon, m.start()))
    return sorted(found, key=found.get)


def degrees(text: str) -> list[str]:
    return [name for name, rx in _DEGREES if rx.search(text or "")]


def _sentence(line: str) -> str:
    line = line.lstrip("-–—•*· ")
    cut = re.search(r"(?<=[a-z0-9)%”\"]{2})[.!?](?=\s+[A-Z“\"]|$)", line[30:])
    if cut:
        line = line[:30 + cut.end()]
    if len(line) > MAX_LINE:
        line = line[:MAX_LINE].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return line


def _prose(line: str) -> bool:
    return len(line) >= 40 and not _META.match(line) and line.count("|") < 2 and not line.startswith("http")


def _sentences(lines):
    for line in lines:
        if _prose(line):
            yield from (s for s in re.split(r"(?<=[a-z0-9)][.!?])\s+(?=[A-Z“\"])", line) if _prose(s))


def about_role(parts, skip: str | None = None, company: str = "") -> str | None:
    for kinds in (("role",), ("intro", "required")):
        found = [s for s in _sentences(line for k, line in parts if k in kinds)
                 if not s.lower().startswith("join ") and (not skip or _sentence(s) != skip)]
        if found:       # a sentence that says what you will do beats the section's opening flourish
            for pattern in (r"\byou(?:'|’)ll\b|\byou will\b|\b(?:this|the) (?:intern|role)\b", r"\bintern(?:ship)?\b|\bas an?\b"):
                best = next((s for s in found[:12] if re.search(pattern, s, re.I)), None)
                if best:
                    return _sentence(best)
            own = _plain(company)       # the employer introducing itself is not a summary of the role
            plain = next((s for s in found if not own or own not in _plain(s[:90])), None)
            if plain:
                return _sentence(plain)
    return None


def about_company(parts, company: str) -> str | None:
    found = next(_sentences(line for k, line in parts if k == "company"), None)
    if not found and company:
        name = re.escape(company.strip())
        starts = re.compile(rf"^(?:At {name}\b|{name}(?:,[^,]{{0,60}},)? (?:is|builds|makes|helps|provides|develops|was)\b)", re.I)
        found = next((s for s in _sentences(line for _, line in parts) if starts.match(s)), None)
    return _sentence(found) if found else None


def describe(title: str, text: str, company: str = "") -> dict:
    parts = sections(text, company)
    required = posting_skills("\n".join(line for k, line in parts if k == "required"))
    skills = required or posting_skills(title + "\n" + "\n".join(line for k, line in parts if k not in ("company", "other")))
    employer = about_company(parts, company)
    return {"about": about_role(parts, employer, company), "company_about": employer,
            "skills": skills[:MAX_SKILLS], "skills_required": bool(required),
            "degree": degrees(title + "\n" + "\n".join(line for k, line in parts if k not in ("company", "other")))}
