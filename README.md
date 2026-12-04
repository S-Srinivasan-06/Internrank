# InternRank

Local-only internship search and ranking. Search with keywords or plain English, expand the keywords (editable), pull postings from employer boards and public job feeds, apply any active eligibility filters **before** ranking, and rank what is left with SQLite FTS5 (BM25).

No hosted database, no scraper, no auto-apply, no mandatory AI key.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # optional: add keys
uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000.

- **Live mode is the default, and needs no key.** It reads the public job-board APIs that Greenhouse, Lever and Ashby publish for each company. These are the same JSON feeds the companies' own careers pages use. Manage boards in **Sources** in the top bar. The starting boards are Palantir (Lever), Stripe (Greenhouse) and OpenAI (Ashby), and every one of their slugs resolved on 4 Dec 2026. Only internship postings that contain a search keyword are kept. A board that fails shows a warning while the other boards still search.
- **Public feeds (on in live mode):** [Remotive](https://github.com/remotive-com/remote-jobs-api), [Arbeitnow](https://www.arbeitnow.com/api/job-board-api), [Jobicy](https://jobicy.com/jobs-rss-feed) and [Hacker News via Algolia](https://github.com/algolia/hn-search). InternRank links to each publisher's posting and only matches internships and related early-career roles. It scans up to the first page of Arbeitnow and the first 100 internships in Jobicy's seven-day window. HN uses recognisable internship titles in top-level comments from the latest monthly hiring thread. Confirm every lead at the original link.
- **Feed freshness:** Remotive publishes on a 24-hour delay and the app loads its feed at most every six hours per process. Jobicy delays publishing jobs to its feed and the app refreshes it at most hourly per process. These two snapshots respect publishers' request guidance. A missing lead from any discovery feed does not mark a posting taken down. Employer boards are still revalidated every search.
- **SearXNG (optional):** run a [self-hosted instance](https://docs.searxng.org/admin/installation-docker.html), enable `json` under `search.formats` in its `settings.yml`, and configure `SEARXNG_URL=http://127.0.0.1:8080` in `.env` (or your local base URL). Restart InternRank. It uses the instance's [JSON search API](https://docs.searxng.org/dev/search_api.html) for job leads and cited company research. Enable upstream engines whose terms permit your use.
- **Brave Search (optional):** an existing `BRAVE_API_KEY` still enables additional web results. You can manage the key in Sources.
- **Demo toggle** (top bar): switches to `app/fixtures/listings.json`, and every card is labelled "Demo". The choice is saved. Seven fixtures are modelled on real postings and the rest are fictional (`.example` domains).
- **Terminal check:** `python -m app.cli "AI agent intern"` runs one live search with the same rules and prints matches, items to verify and rejections.
- **Keyword expansion**: set `GEMINI_API_KEY` for one optional Gemini call per search. Without it, or if the call fails, a local synonym map is used. The keywords are always shown and editable.

## Deploy a hosted search preview

Import the repository into Vercel with the FastAPI preset or deploy a clean checkout from the Vercel CLI. Open the preview once it is ready. For optional model-assisted search, add `GEMINI_API_KEY` in **Settings → Environment Variables** for **Preview**, then redeploy. `GEMINI_MODEL` defaults to `gemma-4-26b-a4b-it`. Keep deployment protection on if the preview uses a personal model key.

The hosted build provides search, per-search filters and source status, with results linking to the original postings. Its search database lasts for one request. Use the local app for saved searches, automatic runs, application tracking, company detail checks, agent ingest and résumé features. The deployment ignores local secrets and data files. To exercise the deployment mode locally, start the same FastAPI entrypoint with `INTERNRANK_HOSTED=1`.


## Broader search and starter queries

Use the **100 starter searches** menu for curated role phrases. It starts with widely useful internship searches and moves toward specialties. Search results use relevance and source quality, with newest publication first when those are tied. When a publisher gives no usable date, InternRank uses first seen.

Vague searches try useful role terms first. A filter-only search such as "anything remote", or a vague search with no keyword candidates, browses available internships with the same active filters. "Decent-paying" turns on paid only; set a minimum stipend for a specific threshold. "Near me" needs an explicit location or a location filter.

## Optional accounts and per-user resumes

1. Apply the migration in supabase/migrations to your Supabase project.
2. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY in the server environment. The app uses the signed-in user's access token for data requests. Enable email confirmation in Supabase Auth and set its Site URL and SMTP configuration. Users can create an account in the Resume dialog and must verify their email before signing in. The app applies separate login and sign-up limits per client and process, alongside Supabase Auth's native limits.
3. Use the Resume button to sign in. The session stays in the open browser tab. Each account has one parsed profile in Supabase. Account mode enables search and the account resume feature. The local tracker, agent ingest and saved searches remain local-app features.
4. Upload a PDF or DOCX. Supabase holds the parsed profile, including extracted text, and no original document. The replacement saves only after parsing succeeds. A concurrent stale replacement returns HTTP 409, so check the current profile before retrying.
5. For a scanned page, optionally set RESUME_VISION_MODEL and GEMINI_API_KEY. Choose a PNG or JPEG, then confirm sending it to the configured Google model. The model transcribes the document and the same resume parser extracts its sections and skills. Check the displayed details before relying on them.

A photo is sent only when you confirm image transcription. Text PDFs and DOCX files are parsed by the server. Users can remove their active profile in the Resume panel.

## Admin analytics and monitoring

Enable the password-protected admin dashboard and connect Prometheus and Grafana using the [setup guide](docs/ADMIN_MONITORING.md).

## Filters (you choose; none are on by default)

Every listing still gets the checks below, shown on its page with the evidence. **Which of them hide a listing is up to you**: the Filters panel turns each one on or off, plus many plain filters. Filters are saved in the local database, so search, the Inbox, saved searches and agent ingest all use the same ones. **My original rules** restores the old fixed set in one click; **Clear** turns everything off.

- **Rule filters:** paid only, pay must be stated, minimum stipend (engineering and research set separately), off-campus, remote roles must allow India, in person starts summer 2027, visa support when abroad, still open, my graduation year (needs a résumé).
- **Plain filters:** work mode (remote / on-site / hybrid), role (engineering / research), India or abroad, closes within N days, hide postings with no deadline, first seen within N days, source type, only or skip these companies, title must contain, skip postings that mention given words, résumé fit at least N, hide what I applied to.
- **Strict mode** hides a listing when an active filter can't be checked from the posting, instead of showing it under *To verify*.
- **Sort:** relevance, highest stipend, soonest deadline, newest, or résumé fit.

The checks:

| Check | Pass | Fail | Unknown → To verify (when its filter is on) |
|---|---|---|---|
| Paid, off-campus | stipend stated | "unpaid", on-campus only | |
| Stipend minimum | guaranteed ≥ your minimum (original rules: ₹40,000/month engineering, ₹20,000 research) | below it, or an "up to" ceiling below it | no amount, or only "up to" |
| Remote | open to India or worldwide | restricted to other countries | countries not stated |
| In person / hybrid | summer 2027 | other start dates | start not stated |
| Overseas in person | visa or work-permit support | no sponsorship | not stated |
| Still open | deadline in the future | closed or past deadline | no deadline |

Ranges use the lower bound. Foreign pay uses fixed approximate rates in `app/config.py`. A search snippet is a lead, not proof: live results usually land in **Needs verification** until you check the original posting.

## Fewer unknowns, and fixing misreads

- **Board fields first:** for Greenhouse, Lever and Ashby postings, the board's own fields override the text patterns. These are Lever's `salaryRange`, `workplaceType`, `country` and locations, Ashby's `compensation`, `workplaceType`, `isRemote` and address, and Greenhouse's `application_deadline`. The evidence names the field, e.g. "Lever field salaryRange: INR 55,000 per month".
- **Answer it yourself:** every unknown check in the detail view has "You checked?" controls: a stipend amount, India allowed or not, visa support, still open, and so on. Your answer is saved for that posting's URL and applied on every later search and scheduled run. "Undo" removes it.
- **Report a misread:** "Wrong?" on a pass or fail lets you correct the check. Each correction also files a report at `GET /api/flags` with what the rules said and the evidence they used, so the patterns can be fixed against real mistakes.

## Saved searches

Save a search, then use **Run now** or the daily schedule (default **14:00 IST**). Both use the same runner. A listing is flagged new only the first time a saved search sees it. **Schedules run only while this app is running**; if it was closed at 14:00, the search runs the next time you start it that day.

## Application tracker

- **Mark applied** on any listing adds it to the **Applied** tab, prefilled with the company, role and link. You can also add one by hand. Status (`Saved → Applied → OA/Assessment → Interview → Offer | Rejected | Ghosted | Withdrawn`), next step and next date are edited inline.
- An application still at *Applied* after more than 21 days with no update is flagged **Ghosted?** in the app and in the sheet.
- **Spreadsheet:** after every change the tracker is written to `TRACKER_PATH` (default `data/applications.xlsx`, gitignored). It has a frozen header, filters, a status dropdown, date formats, a colour per status, and a **Summary** sheet with formulas (counts by status, response rate = OA/Interview/Offer/Rejected ÷ everything except Saved). SQLite stays the source of truth, so edit in the app; the file is rewritten. If the file is open in Excel, the change is still saved and the app says the export was skipped.
- The **Inbox** tab lists stored postings without running a search, including everything agents sent.

## Your résumé (optional, stays on this computer)

**Résumé** in the top bar reads a PDF or DOCX (`app/resume.py`). It runs two PDF text extractors (pypdf, pdfminer), joins words that one of them splits ("SRINIV ASAN"), and keeps the cleaner text. It finds the sections, your degree, institution and graduation year, and your skills with names normalised (pytorch → PyTorch). The file and parsed profile are saved in `data/resume/` and the local database, both gitignored.

- **Eligible batch check:** when a posting names graduation years ("2026/2027 batch only") and your résumé gives yours, a pass/fail check is added. It hides listings only when the **My graduation year** filter is on. When the posting says nothing, no check is added, so no listing drops to "needs verification" because of it.
- **Fit (0–100):** the skills the posting asks for (required vs preferred), which ones you cover, and what's missing. It sits next to the rule status and never changes it.
- **ATS check:** whether the extractors agree, the standard headings, dates, reading order (e.g. right-aligned dates read out of place), the keyword gap (exact, word variant, other name, missing) and wording (em/en dashes, stock phrases). Plain checks, not any vendor's score.
- **Search with:** keyword chips suggested from your skills.
- **Eval:** `python -m eval.resume.score`. Synthetic samples are committed; real résumés and their labels stay in `eval/resume/private/`. See `eval/resume/results.md` and its caveats.

## Company checks (on each listing)

Run in the background and cached for a week per company (`app/company.py`):
- **Verified / Unverified / Mismatch**, with the reasons: does the posting's site or job board match the company name; how old is the domain (RDAP); does the company's careers page link to the job board (robots.txt is checked first). When a posting is hosted on Lever, Greenhouse or Ashby, the company's own website isn't guessed. Registries such as India's MCA aren't checked (not implemented). Only public internet domains are ever fetched: a posting URL pointing at an IP address or a private network name is not contacted, and redirects off the company's site are not followed.
- **Open roles** at the company, from its job board, internships first.
- **What sources say**: cited search-result snippets from SearXNG when configured, otherwise from Brave if keyed. With a Gemini key they can be condensed, and a sentence is kept only if its quote appears in the snippet. The panel shows a setup note when both web sources are off.
- **People**: InternRank doesn't collect or store anyone's profile, and doesn't scrape LinkedIn (privacy, and its terms forbid it). Two buttons open a LinkedIn or Google search for the company in your own browser.

## Where the model runs (small open model, optional)

InternRank uses a language model only where a small one is enough and a wrong answer can be caught. Everything that can reject a posting (pay, location, dates, visa, batch) stays rule-based and quotes its evidence.

- **Understanding your search:** one call per search turns your words into 3–5 job-title phrases plus any filters you asked for ("wfh ML internship, must be paid" → remote, paid only). Every filter value is checked against a fixed list, and the exact-word rules always win over the model.
- **Company summary:** search snippets condensed into short sentences. A sentence is kept only if its quote appears word for word in its source.
- **Model:** `gemma-4-26b-a4b-it` on the Gemini API by default (an open Gemma 4 model: 26B parameters, about 4B active per token). Gemma 3 27B is no longer listed on the Gemini API docs. Set `GEMINI_MODEL` to change it, and run `python -m app.llm --check` to list the Gemma models your key can call.
- **Built for small models:** no JSON mode is assumed (replies are parsed from plain text, with or without code fences); there's a self-imposed budget (`LLM_PER_MINUTE`, `LLM_PER_DAY`, since Gemma's limits aren't published); a repeat of the same question within an hour is answered from memory; HTTP 429 or errors fall back to the local rules; the key is sent as a header, never in the URL. The Status panel shows calls, failures, unusable replies and latency.
- **No key:** the app works the same with local rules.

## Freshness and plain-word filters

- **No stale results.** Every search asks each job board for its current list (an unchanged board answers 304 in a few bytes). If a board fails, its results are left out with a warning rather than shown from an old copy. A saved posting that its board no longer lists is marked **Taken down** and hidden from the Inbox (Filters → *Hide postings taken down*); in Applied it shows *Posting taken down*.
- **Words in the search set filters for that search:** "remote", "on-site", "hybrid", "in India" or an Indian city, "abroad", "paid". The page shows *From your search: Remote only* with an **Ignore** link; your saved filters don't change.

## Speed and keys

`/` search · `j` / `k` move · `o` or Enter open · Esc back · `?` help. The page refreshes the Inbox and Applied tabs when something changes (a cheap poll every 30 s, paused in a background tab). Static files are content-hashed and cached for a year. The **Status** section in Sources shows each source's success, latency and whether it is paused. Lighthouse (desktop, localhost): Performance 100, Accessibility 100, Best Practices 100. See [docs/SCALING.md](docs/SCALING.md) for what is built and what changes at 100× traffic.

## Agents

- **Ingest:** an agent posts openings to `POST /api/ingest` (header `X-Ingest-Token`, schema at `GET /api/ingest/schema`). They go through the same dedupe, facts and rules as a search. Errors name the posting, the field and the fix. See [docs/AGENT_INGEST.md](docs/AGENT_INGEST.md).
- **Bridge:** Claude Code and Codex hand each other tasks through `.bridge/`. See [docs/BRIDGE.md](docs/BRIDGE.md).
- **Health:** `GET /healthz` returns 200 when the database answers, and 503 otherwise.

## Tests and evaluation

```bash
pytest -q                 # includes: duplicates, pay floors, India eligibility, visa, schedule, job-board APIs and their structured fields, your answers, misread reports, settings, mocked Brave/Gemini, agent ingest, bridge queue, healthz, tracker + xlsx export, résumé parser, fit, ATS check, batch rule
python -m eval.resume.score   # résumé parser: section F1, skills recall, education, fit vs your ratings -> eval/resume/results.md
python -m eval.run_eval   # literal vs expanded keywords on 10 labelled queries -> eval/results.md
```

Result on the demo fixtures (local synonym map, no LLM): **31/32** relevant results in the top 5 with expansion vs **21/32** literal, **0** hard-constraint violations. The fixtures, labels and synonym map were written by the same author, so treat this as a sanity check, not a benchmark.

## Layout

```
app/  main.py (API) · engine.py (pipeline) · facts.py (extraction) · rules.py (eligibility) · ingest.py (agent ingest) · tracker.py (applications, xlsx) · resume.py (parser, fit, ATS check)
      expand.py · sources.py (Greenhouse, Lever, Ashby) · discovery.py (public feeds, SearXNG) ? providers.py (composition, Brave, demo) · cli.py · store.py (SQLite + FTS5) · scheduler.py · canon.py
tools/   bridge.py (Claude Code ↔ Codex task queue, see .bridge/)
static/  index.html · app.js · styles.css
tests/   eval/   docs/screenshots/
```

The screenshots in `docs/screenshots` show live mode. They were captured on a build machine that couldn't reach the job boards, so the network was stubbed with responses in each API's real JSON format, using fictional companies (Northwind AI, Lumen Labs, Orbit AI). Everything else in those screenshots runs the real app code: the source adapters, rules, ranking, warnings and UI.

## Design notes

- **Colours:** white, lavender and charcoal, with one muted red kept for rejections.
- **Shapes:** containers (cards, panels) are square, with 1px charcoal borders and a small offset shadow. Every control (buttons, search bar, chips, tags, segmented filters, switch) is a full pill. All rounding uses that one radius, and nested pills keep concentric curves.
- **Motion:** 180 ms transitions on transform and shadow only. The tab underline slides between tabs. The background dot grid drifts using a composited `transform`, so it doesn't repaint the page. All motion turns off under `prefers-reduced-motion`.
- **Logo:** `static/logo.svg`, also used as the favicon. Its bars shift when you hover the brand.
- **Fonts:** Roboto for body text. Headings use Comic Sans MS where it is installed and fall back to the bundled Comic Neue. Both fonts are served from `static/fonts/` (SIL OFL), so the app makes no request to Google Fonts.
