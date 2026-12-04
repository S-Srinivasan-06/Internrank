# InternRank

Local-only internship search and ranking. Search with keywords or plain English, expand the keywords (editable), pull leads from Brave Search, apply hard eligibility rules **before** ranking, and rank what is left with SQLite FTS5 (BM25).

No hosted database, no scraper, no auto-apply, no mandatory AI key.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # optional: add keys
uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000.

- **Demo mode** (default without `BRAVE_API_KEY`, or with `DEMO_MODE=1`): results come from `app/fixtures/listings.json`, labelled "Demo fixture" on every card. Seven fixtures are modelled on real postings seen on 4 Dec 2026 and link to them; the rest are fictional (`.example` domains) and exist to exercise the rules.
- **Live mode**: set `BRAVE_API_KEY`. One Brave request per keyword (up to 4).
- **Keyword expansion**: set `GEMINI_API_KEY` for one optional Gemini call per search. Without it, or if the call fails, a local synonym map is used. The keywords are always shown and editable.

## Hard rules (applied before ranking)

| Rule | Pass | Fail | Unknown → Needs verification |
|---|---|---|---|
| Paid, off-campus | stipend stated | "unpaid", on-campus only | |
| Stipend floor | guaranteed ≥ ₹40,000/month (engineering) or ₹20,000 (research) | below floor, or an "up to" ceiling below floor | no amount, or only "up to" |
| Remote | open to India or worldwide | restricted to other countries | countries not stated |
| In person / hybrid | summer 2027 | other start dates | start not stated |
| Overseas in person | visa or work-permit support | no sponsorship | not stated |
| Still open | deadline in the future | closed or past deadline | no deadline |

Ranges use the lower bound. Foreign pay uses fixed approximate rates in `app/config.py`. A search snippet is a lead, not proof: live results usually land in **Needs verification** until you check the original posting.

## Saved searches

Save a search, then use **Run now** or the daily schedule (default **14:00 IST**). Both use the same runner. A listing is flagged new only the first time a saved search sees it. **Schedules run only while this app is running**; if it was closed at 14:00, the search runs the next time you start it that day.

## Tests and evaluation

```bash
pytest -q                 # 23 tests: duplicates, pay floors, India eligibility, visa, schedule, mocked Brave/Gemini
python -m eval.run_eval   # literal vs expanded keywords on 10 labelled queries -> eval/results.md
```

Result on the demo fixtures (local synonym map, no LLM): **31/32** relevant results in the top 5 with expansion vs **21/32** literal, **0** hard-constraint violations. The fixtures, labels and synonym map were written by the same author, so treat this as a sanity check, not a benchmark.

## Layout

```
app/  main.py (API) · engine.py (pipeline) · facts.py (extraction) · rules.py (eligibility)
      expand.py · providers.py (Brave, demo) · store.py (SQLite + FTS5) · scheduler.py · canon.py
static/  index.html · app.js · styles.css
tests/   eval/   docs/screenshots/
```

## Design notes

- **Colours:** white, lavender and charcoal, with one muted red kept for rejections.
- **Shapes:** containers (cards, panels) are square, with 1px charcoal borders and a small offset shadow. Every control (buttons, search bar, chips, tags, segmented filters, switch) is a full pill. All rounding uses that one radius, and nested pills keep concentric curves.
- **Motion:** 180 ms transitions on transform and shadow only. The tab underline slides between tabs. The background dot grid drifts using a composited `transform`, so it doesn't repaint the page. All motion turns off under `prefers-reduced-motion`.
- **Logo:** `static/logo.svg`, also used as the favicon. Its bars shift when you hover the brand.
- **Fonts:** Roboto for body text. Headings use Comic Sans MS where it is installed and fall back to the bundled Comic Neue. Both fonts are served from `static/fonts/` (SIL OFL), so the app makes no request to Google Fonts.
