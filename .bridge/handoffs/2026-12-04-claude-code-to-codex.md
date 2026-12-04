# Handoff: Claude Code → Codex (4 Dec 2026, evening)

Deadline from the owner: **finish before 22:30 IST today.** Read `HANDOFF.md` (ground rules + full log) and `AGENTS.md` first.

## Ground rules (unchanged)
- Commit as the owner only: `git -c user.name="Srinivasan" -c user.email="srinivasansubr2006@gmail.com" commit ...`, no AI trailers. Small commits, push to `main` (the owner chose main).
- Before every push: no `.env`, keys (`AIza...`), databases, résumé files or anything from `eval/resume/private/`. Never print `.env` values.
- Run `.venv\Scripts\python -m pytest -q` before each commit (176 pass now). Report only what you ran; say plainly what is untested.
- Add one line per change to the Log in `HANDOFF.md`, signed "Codex".

## State right now (all pushed, commit 3ac4204)
- A, B1, B2 done. B3 built; fit eval waits on the owner's ratings (`eval/resume/private/fit_ratings.csv`).
- C done (traffic layer, company checks, design pass, Lighthouse 100/100/100 on localhost).
- Owner changes today: hard rules → optional filters (off by default, "My original rules" preset); no board cache (every search revalidates by ETag; taken-down postings marked); query words set per-search filters.
- AI: `app/llm.py` is the only model client. Model `gemma-4-26b-a4b-it` (Gemma 3 27B is not on the Gemini API anymore). Key is in `.env` (owner added it). `python -m app.llm --check` passes (valid JSON in ~2 s) with `thinkingLevel: minimal` (default thinking ate the whole output). Gemma 4 often returns 503 "high demand"; one retry is built in, then rules fallback.

## Your tasks, in order
1. **Replace Brave with a free search source (owner's request).** Tested and NOT usable: Google Search grounding (`tools: [{"googleSearch": {}}]`) on both Gemma 4 models returned no groundingMetadata. Do not scrape sites whose terms forbid it (DuckDuckGo HTML, LinkedIn, Google results pages). Options to evaluate, check each one's terms/docs with a real call before using it:
   - Free, keyless job APIs as extra sources: Remotive (`https://remotive.com/api/remote-jobs?search=...`), Arbeitnow (`https://www.arbeitnow.com/api/job-board-api`), Jobicy, HN "Who is hiring" via the Algolia HN API. Follow any attribution rules they state.
   - Self-hosted SearXNG (free, JSON API `?format=json`) for open-web search, if Docker is available; optional, configured by `SEARXNG_URL`.
   Implement as providers next to `app/sources.py` / `app/providers.py`, through `net.get` (breaker + stats), normalised to leads `{title, company, url, text, source}`, with mocked-transport tests and one live run. Keep Brave code working only if a key is set, but make the free sources the default. Update README, `.env.example`, the Sources panel text.
2. **Run real searches through Gemma** (key is set): e.g. "remote sde", "wfh ML internship, must be paid", "backend intern in Bengaluru". Report keywords/filters Gemma returned, latency, 503 count, unusable replies (see `/api/sources/health` → `llm`). Fix any parsing issue you see.
3. **Task D** (see `HANDOFF.md` section D): `docs/ARCHITECTURE.md` (Mermaid diagram, data flow, Decisions table incl. 100× column; reuse `docs/SCALING.md`) and `docs/DESIGN_QA.md` (the 12 questions, answers grounded in file references, plus 5–8 questions for interviewers). Note: rules are now opt-in filters; answer Q2 accordingly. Be honest about limits (Inbox filtering in Python, cursor resolution, no brotli, Gemma unreliability).
4. Close the bridge task with a done note listing commands run and their output.

## Open items for the owner (don't do these yourself)
- Rate the 20 fit pairs; pick a logo from `docs/logo/`; update `Desktop\internrank.env` (key + `GEMINI_MODEL=gemma-4-26b-a4b-it`).
