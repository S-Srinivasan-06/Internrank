# InternRank API v2 (contract for the redesigned UI)

All JSON. Works the same locally (`uvicorn app.main:app`) and on Vercel. The server is stateless per request:
the UI keeps the user's filters in localStorage and sends them with each request.

## POST /api/search
Request: `{"query": "remote AI agent intern", "filters": {...filter prefs, see /api/filters}, "page": 1}`
Response:
```json
{
  "query": "remote AI agent intern",
  "keywords": ["AI agent intern", "LLM intern"],
  "understood_by": "gemma-4-26b-a4b-it",        // or "rules" when the model is off/unavailable
  "from_query": {"work_mode": "remote"},          // filters read from the words, this search only
  "total": 37, "page": 1, "page_size": 25,
  "results": [Card, ...],                         // status "match" or "needs_verification", best first
  "filtered_out": 12,                             // count hidden by active filters
  "timings_ms": {"understand": 900, "embed": 450, "retrieve": 35, "total": 1450},
  "index": {"built_at": "2026-12-05T10:00:00Z", "jobs": 2140, "sources_ok": 7, "sources_failed": 0}
}
```
Card:
```json
{"id": "a1b2c3d4e5f6", "title": "...", "company": "...", "url": "https://...", "source": "Lever board: palantir",
 "source_type": "ats|direct|university|aggregator", "location_summary": "Remote · India only", "work_mode": "remote|onsite|hybrid|null",
 "pay_monthly_inr": 50000, "pay_status": "known|upto_only|paid_amount_unknown|unclear_period|unknown|unpaid",
 "deadline": "2027-01-15", "published_at": "2026-11-30T00:00:00Z", "gone_at": null,
 "status": "match|needs_verification", "reasons": [{"rule": "Stipend", "result": "unknown", "detail": "..."}],
 "why": {"keyword_hits": ["agent", "LLM"], "semantic": 0.71, "bm25_rank": 3, "semantic_rank": 1},
 "snippet": "first ~220 chars", "internship": true}
```

## POST /api/cron/refresh, POST /api/cron/embed
Bearer `CRON_SECRET`. `refresh` rebuilds the job index and embeds up to 60 postings; `embed` embeds the next 60
(call it a minute or more apart). Both return counts, and `embed_error` when Google refuses.

## GET /api/job/{id}
Card plus `"text"` (full posting text), `"checks"` (every check: rule, result pass|fail|unknown, detail, evidence, active), `"facts"`.
## GET /api/job/{id}/verify
`{"still_listed": true|false|null, "checked_at": "..."}`: re-asks the source live (null = source can't be checked).

## POST /api/chat
Request: `{"messages": [{"role": "user", "content": "which remote ML internships pay over 40k?"}, ...], "filters": {...}}`
Response: `{"answer": "Two fit: ... [1] ... [2]", "citations": [{"n": 1, "id": "a1b2...", "title": "...", "company": "...", "url": "..."}],
"jobs": [Card, ...], "model": "gemma-4-26b-a4b-it", "fallback": false}`
`fallback: true` means the model was unavailable; `answer` then says so and `jobs` are the retrieved matches.
Answers only ever cite jobs in `jobs`; the UI should render `[n]` as links to the cited card.

## GET /api/filters
`{"defaults": {...}, "original": {...}}`: filter keys and defaults (same keys as `app/filters.py` DEFAULTS).

## GET /api/status
`{"hosted": bool, "accounts": bool, "llm": bool, "llm_model": "...", "index": {...}}`

## Accounts (when `accounts` is true): unchanged
`POST /api/account/login`, `POST /api/account/signup`, `GET|POST|DELETE /api/resume` (Bearer token).
