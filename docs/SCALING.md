# How InternRank holds up, and what changes at scale

The pipeline: **sources → normalise → dedupe → facts → checks → store → filters → rank → UI**. Every stage is a plain
function (`app/sources.py`, `engine.dedupe`, `facts.extract`, `rules.evaluate`, `filters.passes`, `engine.rank`,
`store.upsert_listing`), so each can be tested and swapped on its own.

## What is built (and why it earns its place)

| Concern | What it does | Where |
|---|---|---|
| Slow work off the request path | In-process job queue (2 worker threads, dedupe by key, results kept 1 h) for company checks and re-checks | `app/jobs.py` |
| Flaky sources | Timeouts, 2 retries with full jitter, a circuit breaker per source (3 failures → skip for 1 min, doubling to 1 h) | `app/net.py` |
| Fresh results without re-downloading | No time-based employer-board cache: a posting can go up and come down within minutes. Every search asks every board, sending the last ETag as `If-None-Match`; an unchanged board answers 304 with 0 bytes (live, 4 Dec 2026: repeat search 2.3 s, all three boards 304, instead of 5.9–15.4 MB each). A failing board's results are left out with a warning, never replaced by an old copy. Stored postings a board stops listing are marked taken down. | `app/sources.py`, `engine.sync_boards` |
| Public discovery feeds | Remotive and Jobicy use process-local snapshots for publisher-requested refresh intervals. Arbeitnow and the monthly HN thread are queried per search. Discovery results never establish a takedown. | `app/discovery.py` |
| Abuse and cost | Token buckets: ingest 10 burst / 30 per min, search 5 burst / 12 per min, per client. Filter changes re-rank locally (`/api/rerank`) so they never cost a search. | `app/observe.py`, `app/main.py` |
| Polling cost | `/api/changes` is three indexed `COUNT`s; an idle poll is byte-identical, so it is answered 304. List endpoints carry weak ETags. | `app/main.py`, `app/store.py` |
| Static assets | Content-hashed names with `Cache-Control: immutable`, gzip (brotli not done: it needs an extra package), one preloaded font, no framework | `app/assets.py` |
| Database | SQLite in WAL mode (readers never wait for the writer), `synchronous=NORMAL`, indexes on the columns the change feed, Inbox order and run history use, FTS5 for keyword ranking. **Not yet in SQL:** the Inbox loads every stored listing and applies your filters, sort and paging in Python (plus one application lookup per row). That is fine for a few thousand listings and is the first thing to move into SQL. | `app/store.py`, `app/main.py` |
| Seeing what happens | JSON log line per request with a request id (echoed as `X-Request-ID`), per-route p50/p95, per-source success/latency/breaker on the Status panel and `/api/sources/health`, `/healthz` | `app/observe.py`, `app/net.py` |

Lighthouse 12.8.2, desktop preset, home page served by the app on this machine (4 Dec 2026): **Performance 100,
Accessibility 100, Best Practices 100**; FCP 0.3 s, LCP 0.4 s, TBT 0 ms, CLS 0.001, 94 KiB. This was measured on
localhost, so network latency is not included. Scores and metrics (screenshots trimmed): `docs/lighthouse-desktop.json`.

## Upgrade path (not built; what changes at 100× traffic)

| Today | When it stops being enough | Next step |
|---|---|---|
| SQLite + FTS5, one process | several writers, or data beyond one machine | **Postgres**: same schema, `tsvector` + GIN index for keyword search (or OpenSearch if ranking needs grow), `INSERT … ON CONFLICT DO NOTHING` for ingest dedupe, connection pooling |
| In-process job queue | jobs must survive restarts or run on several machines | **Redis + RQ**, or a Postgres jobs table with `SELECT … FOR UPDATE SKIP LOCKED`; the `submit/get` interface stays |
| In-memory ETag store and breakers | more than one API process | **Redis** for the last ETag + body per board (key `board:<ats>:<slug>`), breaker state and rate-limit buckets, so every replica shares them |
| One uvicorn process | CPU-bound ranking or many users | **Horizontal API replicas** behind a load balancer. The API is stateless once the cache, queue and limits live in Redis. |
| Inbox filters in Python | more than a few thousand stored listings | **push filters into SQL**: structured columns (mode, country, role, pay, deadline) instead of JSON facts, a `WHERE` per filter, keyset pagination, one join for applications |
| `/api/changes` cursor is a timestamp with 1 s resolution compared with `>` | a listing created in the same second the cursor moved is never announced (rare, harmless here) | an **id/sequence cursor** (or `rowid`), which also makes the feed exact for SSE |
| Polling `/api/changes` | many open tabs | **Server-Sent Events** from a change feed (Postgres `LISTEN/NOTIFY`), still behind the same endpoint contract |
| Logs on stdout | more than one machine | ship the JSON lines to a log store; alert on per-source success rate and ingest 4xx/5xx rate |
