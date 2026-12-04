# Handoff: InternRank (and related work) for Claude Code

Owner: S. Srinivasan (srinivasansubr2006@gmail.com), KIIT B.Tech CSE 2024–2028.
Repo: https://github.com/S-Srinivasan-06/internrank (branch `main`, **public**). Written 4 Dec 2026, rewritten after the
first push. From here on the owner continues with Claude Code. Read this file fully before changing anything.

## Getting started in Claude Code
```
git clone https://github.com/S-Srinivasan-06/internrank
cd internrank
python -m venv .venv && .venv\Scripts\activate      # Windows (owner's machine); use source .venv/bin/activate elsewhere
pip install -r requirements.txt
pytest -q                                            # expect 34 passed
python -m app.cli "AI agent intern"                  # FIRST real live run, see "State at handoff"
```
`.env` is not in the repo. Copy `.env.example` to `.env` if keys are needed; never commit it. The repo is public, so
check every diff for keys, personal data and the owner's résumé before pushing.

## Ground rules from the owner (do not break)
- **Commits are authored by the owner only.** Use `git -c user.name="Srinivasan" -c user.email="srinivasansubr2006@gmail.com" commit ...`.
  Add **no** `Co-Authored-By`, session links or other AI trailers to commits or PRs.
- **Local only.** No deployment, no hosted database, no required AI key, no auto-apply. No scraping: live data comes only from
  documented public APIs (Greenhouse, Lever, Ashby job-board APIs, Brave Search API).
- **Never commit or print secrets.** Keys live in `.env` (gitignored). A Gemini key was once pasted in chat; treat it as leaked
  and assume the owner has rotated it.
- **Don't upload the owner's résumé** or personal data to any external service without asking first.
- **Bridge with Codex / "dots":** the owner may ask you to coordinate through a local bridge. Use it only through each tool's
  official CLI or app, signed in as the owner. Do not pass one service's sign-in tokens to another, drive claude.ai or
  ChatGPT web pages with scripts, or use extra accounts or loops to get around usage limits. Prefer coordinating through git:
  one branch per agent, notes in this file under "Log", and the owner reviews and merges.

## What InternRank is
A local paid-internship finder. You type a query, the keywords are expanded (and you can edit them), postings are pulled
from live sources, **hard eligibility rules run before ranking**, and survivors are ranked with SQLite FTS5 BM25.
Three outcomes: **Match** (all rules pass), **To verify** (nothing failed, something unknown), **Rejected** (a rule failed,
never ranked).

Stack: Python 3.11+, FastAPI, SQLite (FTS5), plain HTML/CSS/JS (no framework), httpx, pytest.

```
pip install -r requirements.txt
cp .env.example .env            # optional: BRAVE_API_KEY, GEMINI_API_KEY
uvicorn app.main:app --port 8000   # open http://127.0.0.1:8000
python -m app.cli "AI agent intern"  # live check in the terminal
pytest -q                          # 34 tests, all passing at handoff
python eval/run_eval.py            # literal vs expanded keyword eval -> eval/results.md
```

## Architecture (app/)
| File | Role |
|---|---|
| `config.py` | env, stipend floors (eng ₹40,000/mo, research ₹20,000/mo), fixed FX rates, `save_brave_key()` writes `.env` |
| `canon.py` | canonical URLs (dedupe), source type: direct / ats / university / aggregator |
| `facts.py` | regex extraction from posting text: pay, location/remote countries, start, visa, deadline, campus. `apply_structured()` overrides with job-board API fields |
| `rules.py` | `evaluate(facts, overrides)` -> checks pass/fail/unknown + status. `FACT_RULES`/`RESULT_RULES` define what a user can answer |
| `expand.py` | keyword expansion: one optional Gemini call, else local synonym map. `text_has` = word-prefix match |
| `sources.py` | `BoardsProvider` (Greenhouse/Lever/Ashby public APIs, 15-min cache, internship + keyword filter), `LiveProvider` (boards + Brave, per-source warnings, raises only if every source fails) |
| `providers.py` | `DemoProvider` (fixtures), `BraveProvider`, `get_provider(store)` picks demo vs live from saved settings |
| `store.py` | SQLite: listings + FTS, saved_searches, runs, seen, settings, overrides (user answers), flags (misread reports) |
| `engine.py` | dedupe -> extract -> structured merge -> overrides -> rules -> rank (BM25 + source rank) |
| `scheduler.py` | daily 14:00 IST run per saved search while the app runs; catches up on start |
| `main.py` | API: `/api/status`, `/api/settings` (demo toggle, boards, write-only Brave key), `/api/expand`, `/api/search`, `/api/listing/{id}`, `PUT /api/listing/{id}/override`, `/api/flags`, `/api/saved...` |
| `cli.py` | terminal live search |

UI: `static/index.html`, `app.js`, `styles.css`, `logo.svg`, bundled fonts (Roboto + Comic Neue, OFL). Design system:
white / lavender / charcoal, square containers with a 1px border and offset shadow, pill-shaped controls, 180 ms transitions,
a drifting background pattern moved by transform. Keep this style.

## State at handoff
- Live mode is the default. Default boards: Palantir (Lever), Stripe (Greenhouse), OpenAI (Ashby). All three slugs were
  confirmed to exist on 4 Dec 2026. The Demo toggle in the top bar switches to labelled fixtures.
- **Not yet verified against the real network.** The build sandbox couldn't reach any job board (proxy 403). The adapters are
  written to each API's documented JSON shape and tested with mocks. **First task: run `python -m app.cli "AI agent intern"`
  on the owner's machine and fix any field-shape surprises.** Watch especially for: Ashby `compensation.summaryComponents`
  intervals, Lever `salaryRange.interval` values, Greenhouse `content` escaping.
- Screenshots in `docs/screenshots` show live mode with a stubbed network and fictional companies (see README). Retake them
  with real data once the live run works, keeping any personal data out.
- On GitHub since 4 Dec 2026: 7 commits, all authored by the owner with no trailers. History was scanned for API-key
  patterns before the push (none found; `BSA-secret-123` in `tests/test_sources.py` is a fake test value).

## Next task: résumé in, start to finish
Goal: the pipeline should start from the owner's résumé, not only from a typed query. Build it in this order, with tests and a
small labelled eval for each step, in the same plain style (no new heavy dependencies unless needed; `pypdf` and
`python-docx` are fine).

1. **Résumé parser** (`app/resume.py`, `POST /api/resume` upload, stored locally only)
   - PDF/DOCX -> text (try pypdf and pdfminer and keep the cleaner result; detect word-split artefacts like "SRINIV ASAN").
   - Sections: contact, education (degree, institution, grad year), experience, projects, skills, certifications.
   - Output a profile: skills (normalised, e.g. "PyTorch" == "pytorch"), domains (ML, CV, backend...), grad year, links.
   - Acceptance: on 5 hand-labelled résumés, section F1 >= 0.9 and skills recall >= 0.85. Put labels in `eval/resume/`.
2. **Profile-driven search**: profile -> suggested keywords (editable chips, same UI as now) and eligibility hints
   (e.g. grad year for "2027/2028 graduates only" postings: add an `Eligible batch` rule that can pass/fail/unknown).
3. **Fit score per listing** (separate from rule status and BM25; never let it override a hard-rule failure)
   - Extract required/preferred skills from the posting; score = weighted coverage by the profile; list missing skills.
   - Show it on cards ("Fit 72%") and in detail ("You have: ... Missing: ..."). Sorting by fit is optional, off by default.
   - Acceptance: on 20 labelled posting/résumé pairs, Spearman correlation with the owner's own ratings >= 0.6.
4. **ATS check** (`app/ats.py`, detail view "Check résumé against this posting")
   - Extraction health: do several extractors agree, any split words, any missing sections, dates parse, no tables or columns
     that scramble the reading order, contact line found.
   - Keyword gap vs this posting: hard skills missing, exact-phrase vs stem matches.
   - Wording flags the owner cares about: em/en dashes, stock AI phrasing ("leveraged", "spearheaded", "delve", ...).
   - Output a short report. **Do not** claim to reproduce any vendor's ATS score.
5. Optional, only if a Gemini key is set: a single AI call to fill in unknown rule checks. Keep an answer only if its
   supporting quote appears verbatim in the posting text, and cache per posting.

## Google Drive (the owner has connected it to Claude Code)
Read freely; **ask before uploading, renaming, sharing or trashing** anything. The Drive connector can usually only modify
files it created; if a change is refused, tell the owner rather than making copies.
- Folder `srinivasan_resume`: `Resume_Original.pdf` (never modify), tailored résumé PDFs per company/role folder (Elip SWE,
  insiderOne ML Small Models, insiderOne Python Backend, ETH Zurich SRF with motivation letter, HyperQuark LLM App Dev,
  HyperQuark CV Research, Priberry CV). Older versions carry an `OUTDATED_vN_` prefix.
- Project Bank (Google Doc, ID `1YVp6fAsCz74bvgWoLa6nuQUtUj9AoodWfcqAup3ibkE`): verified facts and metrics for every
  project. **Use it as the source of truth** for résumé-related features and test fixtures, and never invent metrics.
- Hacktoberfest certificate (Drive file `1ATj5EXmJLTL-UisRIiOUBL1IFvLpT07t`, shared as anyone-with-link).
- For the résumé-parser eval, the tailored PDFs are good real inputs. Label them in `eval/resume/`, but **do not commit
  the owner's résumés or their extracted text to this public repo**: keep them in a gitignored `eval/resume/private/`
  folder and commit only the scoring code plus synthetic samples.

## Other projects (context, mostly done; don't redo)
- **Résumés:** LaTeX generator (XeLaTeX, Kerning=Off) with 8 tailored versions plus an ETH Zurich motivation letter, in the
  owner's Drive `srinivasan_resume` folder. `Resume_Original.pdf` must stay untouched. Rules: no em/en dashes, no AI-sounding
  wording, keep the original links. Removed claims: an Amazon "93% AUROC" (unverified) and BiteSync tests (don't exist).
- **GitHub repos already updated** (as the owner): `research_final_eeg_sz` (README results only, no algorithm, manuscript "in
  preparation"; that repo has its own `CLAUDE.md`: follow `RULES.md`, never edit `path.md`, `PROGRESS.md` is append-only),
  `breast-cancer-detection-model` (Linux metrics 97.72% / 0.9940, CI green), `crowdshield` (parity tolerance 0.06).
- **Open questions for the owner** (ask, don't assume): whether to make the EEG repo private (only the owner can change it
  in GitHub settings), the Hacktoberfest PR count, the Razorpay buildathon result, how work was split with Kritansh, whether
  the CrowdShield Railway demo is still up, the career plan for the ETH letter, and any ECG work (none found, so not claimed).

## Log (append below; newest last; one line per change, with the agent's name)
- 2026-12-04 Claude (claude.ai): InternRank built; live job-board sources; demo toggle; structured fields; user answers and
  misread reports; UI restyle; 34 tests passing. Handoff written.
- 2026-12-04 Claude (claude.ai): pushed to GitHub `main`; handoff rewritten for Claude Code (clone steps, Drive, privacy
  rules for a public repo). Next owner: Claude Code, starting with the real live run.
