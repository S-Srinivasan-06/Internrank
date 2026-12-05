"""The one search pipeline used by interactive search, Run now and the daily schedule.

expand (once) -> provider leads -> canonicalise + dedupe -> extract facts -> hard rules -> store
-> rank eligible results with FTS5/BM25. Rejected listings are never ranked.
"""
import re
from datetime import date, datetime, timezone, timedelta

from . import config, facts, filters, rules
from .canon import canonical_url, host_of, source_type, SOURCE_RANK
from .expand import fts_query, fts_terms, text_has

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist() -> date:
    return datetime.now(IST).date()


def _norm(s: str) -> str:
    s = re.sub(r"\(fictional\)|repost\.?", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def dedupe(leads: list[dict]) -> list[dict]:
    """Same canonical URL -> one lead. Same title+company on different hosts -> keep the direct source."""
    by_url = {}
    for l in leads:
        cu = canonical_url(l["url"])
        l = {**l, "canonical_url": cu, "source_type": source_type(l["url"]), "source_host": host_of(l["url"])}
        previous = by_url.get(cu)
        priority = not l.get("reference_lead"), " board: " in l.get("source", ""), len(l.get("text", ""))
        if previous is None or priority > (not previous.get("reference_lead"), " board: " in previous.get("source", ""), len(previous.get("text", ""))):
            by_url[cu] = l
    best = {}
    for l in by_url.values():
        key = (_norm(l["title"]), _norm(l["company"]))
        cur = best.get(key)
        if cur is None or SOURCE_RANK[l["source_type"]] < SOURCE_RANK[cur["source_type"]]:
            best[key] = l
    return list(best.values())


NAMES = {"IN": "India", "US": "United States", "EU": "EU", "CH": "Switzerland", "GB": "UK", "SG": "Singapore",
         "DE": "Germany", "CA": "Canada", "OTHER": "outside India", "FR": "France", "IE": "Ireland",
         "NL": "Netherlands", "JP": "Japan", "AU": "Australia", "ES": "Spain"}


def location_summary(f: dict) -> str:
    loc = f["location"]
    mode = {"remote": "Remote", "onsite": "On-site", "hybrid": "Hybrid"}.get(loc["mode"], "Mode unknown")
    if loc["mode"] == "remote":
        allowed = loc["remote_allowed"]
        if allowed is None:
            return f"{mode} · countries not stated"
        return f"{mode} · " + ("worldwide" if "*" in allowed else f"{'/'.join(NAMES.get(a, a) for a in allowed)} only")
    return f"{mode} · {NAMES.get(loc['country'], loc['country']) if loc['country'] else 'country not stated'}"


def prefs_of(store) -> dict:
    """Your saved filters (none active by default)."""
    return filters.merge(store.get_setting("filters"))


def rule_profile(store) -> dict | None:
    """The part of your résumé the hard rules use (graduation year), or None if no résumé was uploaded."""
    r = store.get_setting("resume")
    return {"grad_year": r["education"]["grad_year"]} if r and r.get("education", {}).get("grad_year") else None


def reevaluate_all(store) -> int:
    """Re-run the checks on every stored listing (after your filters or résumé change)."""
    profile, prefs = rule_profile(store), prefs_of(store)
    n = 0
    for lid in store.listing_ids():
        it = store.listing(lid)
        f = it["facts"]
        if "batch" not in f:                       # stored before batch extraction existed
            f = f | {"batch": facts.batch_years(f"{it['title']}. {it['text']}")}
        ov = store.overrides(it["canonical_url"])
        eff = rules.apply_overrides(f, ov)
        store.update_eval(lid, rules.evaluate(f, ov, profile, prefs), eff["pay"].get("monthly_inr"), location_summary(eff),
                          facts=f)
        n += 1
    return n


def process(leads: list[dict], store, demo: bool, today: date | None = None) -> list[int]:
    today = today or today_ist()
    profile, prefs = rule_profile(store), prefs_of(store)
    ids = []
    for l in dedupe(leads):
        f = facts.apply_structured(facts.extract(l["title"], l["text"], today), l.get("structured"), today)
        for key in ("published_at", "opens_at", "reference_lead"):
            if key in l:
                f[key] = l[key]
        ev = rules.evaluate(f, store.overrides(l["canonical_url"]), profile, prefs)
        ids.append(store.upsert_listing({
            "canonical_url": l["canonical_url"], "url": l["url"], "title": l["title"], "company": l["company"],
            "source": l.get("source", ""), "source_host": l["source_host"], "source_type": l["source_type"],
            "text": l["text"], "snippet": l.get("snippet", ""), "facts": f, "eval": ev, "status": ev["status"],
            "pay_monthly_inr": f["pay"].get("monthly_inr"), "deadline": f["opening"].get("deadline"),
            "location_summary": location_summary(f), "is_demo": 1 if demo else 0}))
    return list(dict.fromkeys(ids))


def fit_scores(store, items: list[dict], needed: bool) -> dict[int, int | None]:
    """Résumé fit per listing, computed only when a filter or the sort needs it."""
    r = store.get_setting("resume") if needed else None
    if not r:
        return {}
    from . import resume
    return {it["id"]: resume.fit(r, f"{it['title']}\n{it['text']}")["score"] for it in items}


def filter_items(store, items: list[dict], prefs: dict) -> tuple[list[dict], dict[int, int | None], list[dict]]:
    """Plain filters (work mode, country, companies, words, deadline, fit, applied...) on stored listings.
    Returns (kept, fits, dropped). A listing the filters can't answer for (work mode not stated, say) is kept and
    moved to To verify with that reason; one that states something excluded is dropped, with the reason."""
    p = filters.merge(prefs)
    fits = fit_scores(store, items, bool(p["min_fit"]) or p["sort"] == "fit")
    applied = store.applied_listing_ids() if p["hide_applied"] else set()
    kept, dropped = [], []
    for it in items:
        fails, unknown = filters.classify(it, p, applied=applied, fit=fits.get(it["id"]), today=today_ist())
        if fails or unknown:
            it["eval"] = filters.settle(it["eval"], fails, unknown, p["strict"])
            it["status"] = it["eval"]["status"]
        (dropped if it["status"] == "rejected" else kept).append(it)
    return kept, fits, dropped


def rank(store, ids: list[int], keywords: list[str], prefs: dict | None = None) -> dict:
    """Your saved filters plus any given for this search. Listings failing an active filter go to 'rejected'
    (shown as Filtered out) and are never ranked."""
    saved = prefs_of(store)
    p = saved | {k: v for k, v in (prefs or {}).items() if k in filters.DEFAULTS}
    items = [store.listing(i) for i in ids]
    rule_keys = [k for k in filters.DEFAULTS if k in filters.RULE_OF or k.startswith("min_stipend") or k in
                 ("pay_stated_only", "strict")]
    if any(p[k] != saved[k] for k in rule_keys):
        # this search asks for a rule the saved filters don't have ("paid" in the query): re-check in memory only
        profile = rule_profile(store)
        for it in items:
            it["eval"] = rules.evaluate(it["facts"], store.overrides(it["canonical_url"]), profile, p)
            it["status"] = it["eval"]["status"]
    rejected = [i for i in items if i["status"] == "rejected"]
    facets = filters.facets([(i, i["status"] == "rejected") for i in items], p, today_ist())
    kept, fits, dropped = filter_items(store, [i for i in items if i["status"] != "rejected"], p)
    rejected += dropped                       # counted under Filtered out, so the three totals add up
    query = fts_query(keywords)
    scores = store.bm25([i["id"] for i in kept], query) if query else {i["id"]: 0 for i in kept}
    out = {"match": [], "needs_verification": []}
    for it in kept:
        if it["id"] not in scores:
            continue  # no keyword hit: not relevant to this search
        blob = f"{it['title']} {it['text']}".lower()
        it["matched_keywords"] = [k for k in keywords if text_has(blob, fts_terms(k))]
        title = it["title"].lower()
        title_hit = any(text_has(title, fts_terms(k)) for k in it["matched_keywords"])
        it["score"] = scores[it["id"]] + SOURCE_RANK[it["source_type"]] + (0 if title_hit or not keywords else 2)  # bm25: lower is better
        it["fit"] = fits.get(it["id"])
        out[it["status"]].append(it)
    key = filters.sort_key(p["sort"], fits)
    for k in out:
        out[k].sort(key=lambda x: x["canonical_url"])
        out[k].sort(key=lambda x: x["facts"].get("published_at") or x["facts"].get("opens_at") or x["first_seen"], reverse=True)
        out[k].sort(key=lambda x: (key(x), x["score"]))
    out["rejected"] = rejected
    out["facets"] = facets
    return out


def sync_boards(store, provider) -> dict:
    """Mark stored postings that their board no longer lists (filled or taken down) as removed."""
    parts = getattr(provider, "parts", [provider])
    out = {}
    for p in parts:
        for source, urls in getattr(p, "board_lists", {}).items():
            out[source] = store.sync_board(source, {canonical_url(u) for u in urls})
    return out


def search(store, provider, keywords: list[str], filters=None, today=None, *, broaden=False) -> dict:
    keywords = [kw for kw in keywords if fts_terms(kw)]
    leads = provider.search(keywords)
    ids = process(leads, store, provider.name == "demo", today)
    sync_boards(store, provider)
    res = rank(store, ids, keywords, filters)
    if keywords and broaden and not (res["match"] or res["needs_verification"]):
        return search(store, provider, [], filters, today)
    res["browse"] = not bool(fts_query(keywords))
    res["candidate_ids"] = ids
    res["warnings"] = list(getattr(provider, "warnings", []))
    return res


def run_saved(store, provider, sid: int, trigger: str, today=None) -> dict:
    """Run now and the daily schedule both call this. New = never seen by this saved search before."""
    s = store.saved(sid)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        res = search(store, provider, s["keywords"], s["filters"] or {}, today)
        eligible_ids = [i["id"] for i in res["match"] + res["needs_verification"]]
        run_id = store.record_run(search_id=sid, trigger=trigger, started_at=started, status="ok", error=None,
                                  candidates=len(res["candidate_ids"]), matches=len(res["match"]),
                                  verify=len(res["needs_verification"]), rejected=len(res["rejected"]), new_ids=[])
        new = store.mark_seen(sid, eligible_ids, run_id)
        store.db.execute("UPDATE runs SET new_ids=? WHERE id=?", (str(new).replace(" ", ""), run_id))
        store.update_saved(sid, last_run_at=started, last_status="ok", last_error=None, last_new=len(new),
                           last_matches=len(res["match"]), last_verify=len(res["needs_verification"]))
        return {"ok": True, "run_id": run_id, "new_ids": new, "warnings": res["warnings"], "matches": len(res["match"]),
                "needs_verification": len(res["needs_verification"]), "rejected": len(res["rejected"])}
    except Exception as e:  # recorded, shown in the UI, never crashes the scheduler
        store.record_run(search_id=sid, trigger=trigger, started_at=started, status="error", error=str(e)[:300],
                         candidates=0, matches=0, verify=0, rejected=0, new_ids=[])
        store.update_saved(sid, last_run_at=started, last_status="error", last_error=str(e)[:300], last_new=0)
        return {"ok": False, "error": str(e)}
