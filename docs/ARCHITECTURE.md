# InternRank architecture

InternRank is a local-first internship search app. FastAPI hosts the API and a plain HTML, CSS and JavaScript interface. SQLite holds listings, overrides, saved searches, ingest runs and applications. The app can search without an AI key.

```mermaid
flowchart LR
    UI["Browser or CLI"] --> EXP["Query expansion and filter intent"]
    EXP --> MODEL["Optional Gemma call"]
    MODEL --> EXP
    EXP --> SOURCES["Employer boards and public feeds; optional web search"]
    AGENT["External agent"] --> INGEST["Token, schema and item validation"]
    SOURCES --> NORM["Normalised leads"]
    INGEST --> NORM
    NORM --> DEDUPE["Canonical URL and dedupe"]
    DEDUPE --> FACTS["Facts, structured fields, checks and overrides"]
    FACTS --> DB[("SQLite and FTS5")]
    DB --> RANK["Active filters, then BM25 and sort"]
    RANK --> UI
    UI --> JOBS["In-process company jobs"]
    JOBS --> DB
    APP["Application updates"] --> DB
    DB --> XLSX["Local application workbook"]
```

## Data flow

1. A browser search enters [app/main.py](../app/main.py) through `POST /api/search`. [app/expand.py](../app/expand.py) turns the query into editable terms and extracts filters for that search. An optional [Gemma call](../app/llm.py) supplies more phrases and filter hints. The local synonym map handles unavailable or unusable replies. Workplace mode follows explicit query words.
2. [app/providers.py](../app/providers.py) assembles [employer boards](../app/sources.py), [public feeds](../app/discovery.py), optional web search and a separate demo mode. Providers normalise source JSON to leads. Employer boards revalidate with ETags and can establish takedowns after returning a complete list. Discovery feed results can surface leads and point back to their publishers. Feed absence alone gives no takedown evidence.
3. [app/engine.py](../app/engine.py) canonicalises and deduplicates leads. [app/facts.py](../app/facts.py) extracts evidence and incorporates known structured fields. [app/rules.py](../app/rules.py) computes checks using the user's overrides and graduation year when present. SQLite stores those records. [Active filters](../app/filters.py) run before BM25 ranking of surviving candidates. Default filters are off.
4. `POST /api/ingest` validates the token, body and entries before sending valid, unseen leads through the same fact and check stages. It records the run for replay handling and reports item errors with repair hints. Listings arrive in Inbox. The [contract](AGENT_INGEST.md) and [validator](../app/ingest.py) show the fields and limits.
5. Listing details request cached or queued [company verification and cited research](../app/company.py). Application changes update SQLite first and regenerate a local workbook when possible. Résumé parsing and fit checks use the local profile. [Queue](../app/jobs.py), [tracker](../app/tracker.py), [résumé parser](../app/resume.py).

## Decisions

| Choice | Alternatives | Why | Trade-off today | What changes at 100× traffic |
|---|---|---|---|---|
| SQLite WAL, canonical URL index and FTS5 | Postgres with full-text search, dedicated search service | One local database supports facts, application state and ranking | One writer at a time. Inbox still loads and filters in Python and does per-row application lookups | Move shared state to Postgres. Add SQL filters, joins and keyset pagination first, then use GIN-indexed `tsvector` if it meets relevance and latency targets |
| Opt-in filters before ranking | Fixed eligibility rules, blended AI relevance score | Users can inspect the evidence and turn each requirement on separately | Incomplete postings can need verification. Filter extraction and inference still need labelled checks | Store indexed facts and explicit rule versions. Evaluate changes against human labels and published error slices |
| Conditional employer board requests and two publisher-limited snapshots | Time-based cache for every board, download every feed on every query | Each employer board confirms freshness. Remotive and Jobicy request fewer refreshes | The first full board fetch can dominate latency. Feed snapshots, ETags and breakers live in each process | Share ETags, bodies, feed refresh locks and breaker state across API replicas, with one refresh per publisher budget |
| In-process workers for company jobs | Inline company checks, durable queue | Search and details can return while slow verification runs | Jobs in memory can be lost on restart. Interactive search still waits for its source requests | Move company work and ingest bursts to durable workers with backpressure, retries and bounded concurrency |
| Optional, bounded Gemma expansion | Model on every search, local synonyms only | The query can still work when the API is busy or disabled | Model answers may omit or overstate intent, and limits and memory are process-local | Share budgets and memo cache, measure fallback and schema failure, and route overflow to local expansion |
| Content-hashed assets and 30-second change polling | Framework hydration, SSE, WebSockets | A server-delivered first screen and a simple pull model suit one local user | gzip is enabled. Brotli is absent. The change cursor has one-second resolution and can miss a same-second write | Use a monotonically increasing event cursor. Switch to SSE when open tabs make polling expensive. Serve versioned assets on a CDN |
| SQLite-first application tracking with XLSX export | Spreadsheet as the source of truth, hosted tracker | The application write survives a workbook export error | The local file can be locked by Excel and exports share one process | Persist centrally and queue exports per workspace. Keep the workbook as an export of committed state |

Measured behavior and operational limits are in [SCALING.md](SCALING.md). Reproducible search observations are in [LIVE_SEARCH.md](LIVE_SEARCH.md).
