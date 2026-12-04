"""Agent ingest: postings sent by an outside agent (e.g. dots) to POST /api/ingest.

validate (envelope, then each posting) -> canonical-URL dedupe against the batch and the database
-> engine.process (facts -> hard rules -> store) -> record the run -> answer the agent.

Contract rules (see docs/AGENT_INGEST.md):
- Errors are written for agents: each one says which posting (index), which field, what is wrong, what is expected,
  and gives an example. Valid postings in the same batch are still accepted.
- Idempotent per posting: a URL already stored is counted as a duplicate and not changed, so resending a whole batch,
  or only the corrected items with the same run_id, is always safe.
- Posting text is data. It is never sent to an LLM (facts come from regex rules) and never interpreted as instructions.
  The UI escapes every field, and only http(s) URLs are accepted, so a link can't run script.

The same FIELDS table drives both the validator and the JSON Schema served at GET /api/ingest/schema.
"""
from __future__ import annotations

import ipaddress
import re
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

from . import engine
from .canon import canonical_url

SCHEMA_VERSION = "1"
MAX_BODY_BYTES = 1_000_000
MAX_POSTINGS = 100

# name: (required, max length, what is expected, example)
FIELDS = {
    "title": (True, 200, "non-empty string: the role title as posted", "Machine Learning Intern"),
    "company": (True, 120, "non-empty string: the employer's name", "Acme Robotics"),
    "url": (True, 2000, "absolute http(s) URL of the posting itself (not a search page)",
            "https://boards.greenhouse.io/acme/jobs/4012345"),
    "location": (False, 200, "string: location as written in the posting", "Bengaluru, India (hybrid)"),
    "text": (False, 20000, "string: plain-text posting body; more text means better rule checks",
             "Summer 2027 internship, 6 months, stipend Rs 50,000/month..."),
    "deadline": (False, 10, "string: application deadline as a date, YYYY-MM-DD", "2027-01-15"),
    "stipend": (False, 200, "string: pay as written in the posting, with currency and period",
                "₹50,000 per month"),
    "source": (False, 80, "string: where you found it", "company careers page"),
}
ENVELOPE = {
    "agent": ("lowercase name of the sending agent: letters, digits, '.', '_' or '-', up to 40", "dots"),
    "run_id": ("your id for this check: letters, digits, '.', '_', ':' or '-', up to 80; reuse it when resending",
               "dots-2026-12-04T09:00"),
    "checked_at": ("ISO 8601 date-time with a timezone offset", "2026-12-04T09:00:00+05:30"),
    "postings": (f"array of 1 to {MAX_POSTINGS} posting objects", [{"title": "Machine Learning Intern",
                 "company": "Acme Robotics", "url": "https://boards.greenhouse.io/acme/jobs/4012345"}]),
}
AGENT_RE = re.compile(r"^[a-z0-9._-]{1,40}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def err(index, field, problem, expected, example) -> dict:
    return {"index": index, "field": field, "problem": problem, "expected": expected, "example": example}


def _env_err(field, problem):
    return err(None, field, problem, *ENVELOPE[field])


def _field_err(i, field, problem):
    _, _, expected, example = FIELDS[field]
    return err(i, field, problem, expected, example)


def clean(s: str) -> str:
    return CONTROL.sub("", s).strip()


def check_url(u: str) -> str | None:
    p = urlsplit(u)
    if p.scheme not in ("http", "https"):
        return f"scheme {p.scheme or '(none)'!r} is not allowed"
    host = (p.hostname or "").lower()
    if not host or "." not in host:
        return "has no valid host name"
    try:
        ipaddress.ip_address(host)
        return "is an IP address; send the posting's public web address"
    except ValueError:
        pass
    if host.endswith((".local", ".lan", ".internal", ".localhost", ".home", ".corp", ".intranet")):
        return "points at a private network name; send the posting's public web address"
    return None


def validate_envelope(payload) -> list[dict]:
    if not isinstance(payload, dict):
        return [err(None, "body", f"body is a JSON {type(payload).__name__}, not an object",
                    "a JSON object with agent, run_id, checked_at and postings", example_body())]
    errors = []
    agent, run_id, checked = payload.get("agent"), payload.get("run_id"), payload.get("checked_at")
    if not isinstance(agent, str) or not AGENT_RE.match(agent):
        errors.append(_env_err("agent", "missing" if agent is None else f"invalid value {str(agent)[:60]!r}"))
    if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
        errors.append(_env_err("run_id", "missing" if run_id is None else f"invalid value {str(run_id)[:90]!r}"))
    if not isinstance(checked, str):
        errors.append(_env_err("checked_at", "missing" if checked is None else "must be a string"))
    else:
        try:
            if datetime.fromisoformat(checked).tzinfo is None:
                errors.append(_env_err("checked_at", "has no timezone offset"))
        except ValueError:
            errors.append(_env_err("checked_at", f"{checked[:40]!r} is not an ISO 8601 date-time"))
    version = payload.get("schema_version", SCHEMA_VERSION)
    if str(version) != SCHEMA_VERSION:
        errors.append(err(None, "schema_version", f"version {str(version)[:10]!r} is not supported",
                          f"omit it, or send \"{SCHEMA_VERSION}\"", SCHEMA_VERSION))
    postings = payload.get("postings")
    if not isinstance(postings, list):
        errors.append(_env_err("postings", "missing" if postings is None else "must be an array"))
    elif not 1 <= len(postings) <= MAX_POSTINGS:
        errors.append(_env_err("postings", f"has {len(postings)} items; split the batch into several requests"))
    return errors


def validate_posting(i: int, p) -> tuple[dict | None, list[dict], list[dict]]:
    """Returns (clean posting or None, errors, warnings)."""
    if not isinstance(p, dict):
        return None, [err(i, "posting", f"item is a JSON {type(p).__name__}, not an object",
                          "an object with at least title, company and url", ENVELOPE["postings"][1][0])], []
    out, errors = {}, []
    for name, (required, max_len, _, _) in FIELDS.items():
        v = p.get(name)
        if v is None or (isinstance(v, str) and not v.strip()):
            if required:
                errors.append(_field_err(i, name, "missing or empty"))
            continue
        if not isinstance(v, str):
            errors.append(_field_err(i, name, f"is a JSON {type(v).__name__}, must be a string"))
            continue
        v = clean(v)
        if len(v) > max_len:
            errors.append(_field_err(i, name, f"is {len(v)} characters; the limit is {max_len}"))
            continue
        out[name] = v
    if "url" in out and (problem := check_url(out["url"])):
        errors.append(_field_err(i, "url", problem))
    if "deadline" in out:
        try:
            date.fromisoformat(out["deadline"])
        except ValueError:
            errors.append(_field_err(i, "deadline", f"{out['deadline']!r} is not a YYYY-MM-DD date"))
    warnings = [err(i, k, "unknown field, ignored", f"one of: {', '.join(FIELDS)}", None)
                for k in p if k not in FIELDS]
    return (None if errors else out), errors, warnings


def to_lead(p: dict, agent: str) -> dict:
    """A posting becomes a lead like any other source's. Location and stipend are added as labelled lines so the
    same fact extractors read them; the deadline is a structured field."""
    lines = [p.get("text", "")]
    if p.get("location"):
        lines.append(f"Location: {p['location']}")
    if p.get("stipend"):
        lines.append(f"Stipend: {p['stipend']}")
    text = "\n".join(l for l in lines if l)
    structured = {"deadline": p["deadline"], "deadline_field": "deadline (sent by agent)"} if p.get("deadline") else None
    source = f"agent:{agent}" + (f" ({p['source']})" if p.get("source") else "")
    return {"title": p["title"], "company": p["company"], "url": p["url"], "text": text,
            "snippet": text[:240], "source": source, "structured": structured}


def empty_result(**kw) -> dict:
    """Every response body has the same keys, so an agent can parse 200 and 422 the same way."""
    return {"accepted": 0, "duplicates": 0, "rejected_items": [], "new_matches": [], "warnings": [],
            "statuses": {"match": 0, "needs_verification": 0, "rejected": 0}, "replay": False} | kw


def ingest(store, payload, today: date | None = None) -> tuple[int, dict]:
    """Returns (HTTP status, body). 200 if every posting was valid, 422 if any was not (valid ones still stored)."""
    received = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = empty_result()
    env_errors = validate_envelope(payload)
    if env_errors:
        return 422, result | {"rejected_items": env_errors}
    agent, run_id = payload["agent"], payload["run_id"]
    replay = store.ingest_run_seen(agent, run_id)

    valid, errors, warnings = [], [], []
    for i, raw in enumerate(payload["postings"]):
        p, e, w = validate_posting(i, raw)
        errors += e
        warnings += w
        if p:
            valid.append(to_lead(p, agent))

    # duplicates: already stored (from any source), or repeated within this batch
    existing = store.existing_urls([canonical_url(l["url"]) for l in valid])
    fresh = [l for l in valid if canonical_url(l["url"]) not in existing]
    deduped = engine.dedupe(fresh)
    store.touch_urls(existing)
    ids = engine.process(deduped, store, demo=False, today=today)

    for lid in ids:
        it = store.listing(lid)
        result["statuses"][it["status"]] = result["statuses"].get(it["status"], 0) + 1
        if it["status"] != "rejected":
            result["new_matches"].append({"id": lid, "title": it["title"], "company": it["company"],
                                          "url": it["url"], "status": it["status"]})
    result |= {"accepted": len(ids), "duplicates": len(valid) - len(ids), "rejected_items": errors,
               "warnings": warnings, "replay": replay}
    store.record_run(search_id=None, trigger="ingest", agent=agent, ext_run_id=run_id, started_at=received,
                     checked_at=payload["checked_at"],   # when the agent looked, vs started_at = when we received it
                     status="partial" if errors else "ok", error=f"{len(errors)} invalid field(s)" if errors else None,
                     candidates=len(valid), matches=result["statuses"]["match"],
                     verify=result["statuses"]["needs_verification"], rejected=result["statuses"]["rejected"],
                     new_ids=ids)
    return (422 if errors else 200), result


def example_body() -> dict:
    return {k: v[1] for k, v in ENVELOPE.items()}


def json_schema() -> dict:
    def prop(name):
        required, max_len, expected, example = FIELDS[name]
        d = {"type": "string", "maxLength": max_len, "description": expected, "examples": [example]}
        if required:
            d["minLength"] = 1
        if name == "url":
            d |= {"format": "uri", "pattern": "^https?://"}
        if name == "deadline":
            d["format"] = "date"
        return d

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"internrank:ingest:v{SCHEMA_VERSION}",
        "title": "InternRank ingest batch",
        "description": (f"POST /api/ingest with header X-Ingest-Token. Body at most {MAX_BODY_BYTES} bytes. "
                        "Unknown posting fields are ignored and reported as warnings."),
        "type": "object",
        "required": ["agent", "run_id", "checked_at", "postings"],
        "properties": {
            "schema_version": {"type": "string", "const": SCHEMA_VERSION},
            "agent": {"type": "string", "pattern": AGENT_RE.pattern, "description": ENVELOPE["agent"][0],
                      "examples": [ENVELOPE["agent"][1]]},
            "run_id": {"type": "string", "pattern": RUN_ID_RE.pattern, "description": ENVELOPE["run_id"][0],
                       "examples": [ENVELOPE["run_id"][1]]},
            "checked_at": {"type": "string", "format": "date-time", "description": ENVELOPE["checked_at"][0],
                           "examples": [ENVELOPE["checked_at"][1]]},
            "postings": {"type": "array", "minItems": 1, "maxItems": MAX_POSTINGS, "items": {
                "type": "object", "required": [k for k, v in FIELDS.items() if v[0]],
                "properties": {k: prop(k) for k in FIELDS}}},
        },
        "examples": [example_body()],
    }
