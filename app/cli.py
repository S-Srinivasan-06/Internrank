"""Quick live check from the terminal, without the web UI.

    python -m app.cli "AI agent intern"

Uses the same sources, rules and ranking as the app (demo toggle ignored: always live).
"""
import sys

from . import config, engine, expand
from .providers import live_config
from .sources import LiveProvider
from .store import Store


def main(argv: list[str]) -> int:
    query = " ".join(argv) or "AI agent intern"
    store = Store(config.DB_PATH)
    boards = live_config(store)["boards"]
    exp = expand.expand(query)
    print(f"Query: {query}\nKeywords ({exp['source']}): {', '.join(exp['keywords'])}")
    print(f"Sources: {', '.join(b['company'] or b['slug'] for b in boards) or 'none'}"
          f"{' + Brave Search' if config.BRAVE_API_KEY else ''}\n")
    p = LiveProvider(boards, config.BRAVE_API_KEY)
    try:
        res = engine.search(store, p, exp["keywords"])
    except Exception as e:
        print(f"Failed: {e}")
        return 1
    for w in res["warnings"]:
        print(f"  warning: {w}")
    for label, key in (("MATCHES", "match"), ("NEEDS VERIFICATION", "needs_verification"), ("REJECTED", "rejected")):
        print(f"\n{label} ({len(res[key])})")
        for it in res[key][:15]:
            why = "; ".join(c["detail"] for c in it["eval"]["checks"] if c["result"] != "pass")
            print(f"  - {it['title']} | {it['company']} | {it['location_summary']}\n    {it['url']}"
                  + (f"\n    {why}" if why else ""))
    print(f"\nCandidates found: {len(res['candidate_ids'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
