"""Literal vs expanded keyword search on 10 labelled queries (demo fixtures, full pipeline).

Usage: python -m eval.run_eval   -> prints a table and writes eval/results.md
"""
import json
from datetime import date
from pathlib import Path

from eval.eligibility_fixture import BENCHMARK_FILTERS
from app import engine, expand, filters
from app.canon import canonical_url
from app.providers import DemoProvider
from app.store import Store

TODAY = date(2026, 12, 4)
HERE = Path(__file__).parent
spec = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
fix = {f["id"]: f for f in json.loads(Path("app/fixtures/listings.json").read_text(encoding="utf-8"))}
url2fid = {}
for fid, f in fix.items():
    url2fid.setdefault(canonical_url(f["url"]), fid)
bad_urls = {canonical_url(fix[f]["url"]) for f in spec["ineligible"]}


def top5(keywords):
    store = Store(":memory:")
    store.set_setting("filters", BENCHMARK_FILTERS)   # "violations" are measured against the original rules
    res = engine.search(store, DemoProvider(), keywords, {}, TODAY)
    ranked = res["match"] + res["needs_verification"]        # matches first, then verify, each by BM25
    return [url2fid.get(i["canonical_url"], "?") for i in ranked[:5]], ranked[:5], len(ranked)


rows, tot = [], {"literal": 0, "expanded": 0, "possible": 0, "viol": 0}
for item in spec["queries"]:
    eligible_rel = [f for f in item["relevant"] if f not in spec["ineligible"]]
    possible = min(5, len(eligible_rel))
    out = {}
    for mode, kws in (("literal", expand.literal(item["q"])), ("expanded", expand.local_expand(item["q"]))):
        ids, items, n = top5(kws)
        hits = sum(1 for f in ids if f in eligible_rel)
        viol = sum(1 for it in items if it["canonical_url"] in bad_urls or it["status"] == "rejected")
        out[mode] = (hits, ids, n, viol)
        tot[mode] += hits
        tot["viol"] += viol
    tot["possible"] += possible
    rows.append((item["q"], possible, out))

lines = ["| Query | Relevant & eligible (max 5) | Literal: relevant in top 5 | Expanded: relevant in top 5 | Literal top 5 | Expanded top 5 |",
         "|---|---|---|---|---|---|"]
for q, possible, o in rows:
    lines.append(f"| {q} | {possible} | {o['literal'][0]} | {o['expanded'][0]} | {' '.join(o['literal'][1]) or '(none)'} | {' '.join(o['expanded'][1]) or '(none)'} |")
lines.append(f"| **Total** | **{tot['possible']}** | **{tot['literal']}** | **{tot['expanded']}** | | |")
summary = (f"Relevant results in the top 5: literal {tot['literal']}/{tot['possible']}, expanded {tot['expanded']}/{tot['possible']}. "
           f"Hard-constraint violations in any top 5 (ineligible fixture or rejected status): {tot['viol']}. "
           "Measured with the benchmark's explicit filters (eval/eligibility_fixture.py); by default no filter is on.")
md = "# Literal vs expanded keyword search\n\nDemo fixtures, full pipeline, local synonym map (no LLM), today = 2026-12-04.\n\n" + "\n".join(lines) + "\n\n" + summary + "\n"
(HERE / "results.md").write_text(md, encoding="utf-8")
print(md)
