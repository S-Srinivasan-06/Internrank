"""Response shape for the original web UI (match / needs_verification / rejected lists), served from the fast
job index. Locally each result is also saved to the listings database, so the listing page, "Mark applied",
your answers, fit and company checks keep working with the same numeric ids."""
from __future__ import annotations

from . import config, engine, expand, filters, jobindex, rules
from .canon import canonical_url, host_of


def _card(c: dict) -> dict:
    why = c.get("why") or {}
    return {**c, "source_host": host_of(c["url"]), "matched_keywords": why.get("keyword_hits") or [],
            "reasons": c.get("reasons") or [], "is_demo": 0}


def _save_locally(store, cards: list[dict], prefs: dict, profile) -> list[dict]:
    wanted = {c["id"] for c in cards}
    bodies = {r["id"]: r.get("body") or "" for r in jobindex.store().rows(with_body=True) if r["id"] in wanted}
    out = []
    for c in cards:
        full = jobindex.INDEX.by_id[c["id"]]
        cu = canonical_url(c["url"])
        ev = rules.evaluate(full["facts"], store.overrides(cu), profile, prefs)
        f = full["facts"] | ({"published_at": full["published_at"]} if full.get("published_at") else {})
        lid = store.upsert_listing({
            "canonical_url": cu, "url": c["url"], "title": c["title"], "company": c["company"], "source": c["source"],
            "source_host": host_of(c["url"]), "source_type": c["source_type"], "text": bodies.get(c["id"], ""),
            "snippet": c.get("snippet") or "", "facts": f, "eval": ev, "status": ev["status"],
            "pay_monthly_inr": c.get("pay_monthly_inr"), "deadline": c.get("deadline"),
            "location_summary": c.get("location_summary"), "is_demo": 0})
        out.append(c | {"id": lid})
    return out


def search(store, body, profile) -> dict:
    sent = dict(body.filters or {})
    prefs = sent if config.HOSTED else engine.prefs_of(store) | sent
    if body.query.strip() or body.keywords:
        res = jobindex.search(body.query, prefs, profile=profile, page_size=300, use_llm=body.use_llm,
                              keywords_override=body.keywords, ignore_intent=body.ignore_intent, keep_rejected=True)
    else:
        res = jobindex.browse(prefs, profile=profile, page_size=300)
        res["semantic"] = False
    found = [_card(c) for c in res["results"]]
    if getattr(body, "title_only", False) and res.get("keywords") and not res.get("browse"):
        # "job titles only": one of the search's keywords must be in the title itself
        found = [c for c in found if any(expand.text_has(str(c.get("title") or "").lower(), expand.fts_terms(k))
                                         for k in res["keywords"])]
        res["totals"] = None
    rejected = [_card(c) for c in res.get("rejected", [])][:100]
    if not config.HOSTED:
        merged = filters.merge(prefs) | res["from_query"]
        found = _save_locally(store, found, merged, profile)
        rejected = _save_locally(store, rejected, merged, profile)
    match = [c for c in found if c.get("status") != "needs_verification"]
    verify = [c for c in found if c.get("status") == "needs_verification"]
    failed = res["index"].get("sources_failed") or 0
    return {"keywords": [] if res.get("browse") else res["keywords"], "browse": bool(res.get("browse")),
            "expansion_source": "edited" if body.keywords else
                                ("llm" if res["understood_by"] not in (None, "rules") else "synonym_map"),
            "model": res["understood_by"], "from_query": res["from_query"], "semantic_ranked": False,
            "semantic": res["semantic"], "timings_ms": res["timings_ms"], "index": res["index"],
            "warnings": [f"{failed} job source(s) did not answer at the last refresh"] if failed else [],
            "page": 1, "page_size": 50, "demo_mode": False,
            "facets": res.get("facets"),
            "totals": res.get("totals") or {"match": len(match), "needs_verification": len(verify),
                                             "rejected": len(rejected)},
            "found": res["total"],
            "candidate_ids": [] if config.HOSTED else [c["id"] for c in match + verify + rejected],
            "match": match, "needs_verification": verify, "rejected": rejected}


def rerank(store, ids: list[int], from_query: dict) -> dict:
    """Re-apply your filters to the last results, keeping their order (meaning-only hits stay)."""
    prefs = engine.prefs_of(store) | {k: v for k, v in from_query.items() if k in filters.DEFAULTS}
    items = [it for it in (store.listing(i) for i in ids) if it]
    profile = engine.rule_profile(store)
    for it in items:
        it["eval"] = rules.evaluate(it["facts"], store.overrides(it["canonical_url"]), profile, prefs)
        it["status"] = it["eval"]["status"]
    rejected = [i for i in items if i["status"] == "rejected"]
    kept, fits, dropped = engine.filter_items(store, [i for i in items if i["status"] != "rejected"], prefs)
    rejected += dropped
    if prefs["sort"] != "relevance":
        kept.sort(key=filters.sort_key(prefs["sort"], fits))
    for it in kept:
        it["fit"] = fits.get(it["id"])
    return {"candidate_ids": [i["id"] for i in items],
            "match": [i for i in kept if i["status"] == "match"],
            "needs_verification": [i for i in kept if i["status"] == "needs_verification"], "rejected": rejected}
