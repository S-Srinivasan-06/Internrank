# InternRank interview design Q&A

## 1. Walk through a search. Where is the latency, and how did you measure it?

`POST /api/search` expands the query, fans out to sources, normalises and stores listings, applies active filters and queries FTS5. In one six-query live run, whole search time was **8.94–21.86 s** and successful Gemma HTTP attempts took **1.53–2.02 s**. The first Lever fetch took **9.62 s** and each default board returned five 304s after its first response. Source timings include HTTP, while route timing covers the entire request. The small sample describes this run. [app/main.py](../app/main.py) · [app/engine.py](../app/engine.py) · [app/observe.py](../app/observe.py) · [LIVE_SEARCH.md](LIVE_SEARCH.md)

## 2. Why evaluate rules before ranking, and how do you evaluate rejection precision?

Checks produce pass, fail or unknown evidence. Only active filters can remove a listing, and BM25 runs on survivors. That keeps a high keyword score from hiding an active eligibility failure. The fixture eval with its explicit benchmark filters measured **20/32** relevant top-five hits with literal terms, **31/32** with synonyms and **0** top-five eligibility violations. For rejection precision, label a sample of rejected and unknown postings per rule, verify the quoted evidence, and report true rejections / all reviewed rejections. Correction flags reveal recurring extraction failures. The fixture eval does not estimate live rejection precision. [app/rules.py](../app/rules.py) · [app/engine.py](../app/engine.py) · [eval/run_eval.py](../eval/run_eval.py) · [app/main.py](../app/main.py)

## 3. How would you ingest 10,000 postings per minute from many agents?

At roughly 167 postings/sec, validate and durably enqueue accepted batches, then have bounded workers process them. Enforce a unique database key for authenticated agent identity plus run ID, and a canonical URL uniqueness constraint for listings. Commit a run's outcomes with its writes, then acknowledge the message so retries can safely replay. Set queue-depth and tenant limits, use 429 with Retry-After under load, and send repeatedly failing items to a dead-letter queue. Today ingest is synchronous with a 1 MB body limit and 100-posting cap, so this throughput is a design target. [app/ingest.py](../app/ingest.py) · [app/observe.py](../app/observe.py) · [app/store.py](../app/store.py)

## 4. When would you migrate SQLite to Postgres?

Start when writer lock contention, shared state or query tail latency makes the single-process setup insufficient. Preserve IDs, canonical URLs, overrides and run records, migrate the rows with checksums and counts, verify sampled searches, then switch writes with a rollback point. Move Inbox filtering to indexed structured columns, and benchmark a GIN `tsvector` index against FTS5's prefix matching and BM25 ordering before replacing ranking. Introduce a dedicated search engine if measured relevance, faceting or index volume requires it. [app/store.py](../app/store.py) · [app/expand.py](../app/expand.py) · [SCALING.md](SCALING.md)

## 5. What gets cached, and how is it invalidated?

Employer boards validate their previous body with the source on every search and reuse it only on 304. Remotive and Jobicy use publisher-limited process-local snapshots. Company research is cached a week with a refresh option, successful model replies are memoised for an hour, and breaker cooldowns suppress failing requests. Responses with weak ETags can skip repeat transfers, and content-hashed assets are immutable. Stale-while-revalidate could work for company context when age is visible. Employer-board takedowns require current source confirmation. [app/sources.py](../app/sources.py) · [app/discovery.py](../app/discovery.py) · [app/main.py](../app/main.py) · [app/assets.py](../app/assets.py)

## 6. What makes the ingest contract usable by an agent?

The schema and example live at `GET /api/ingest/schema`. The server checks the shared token before reading the body, bounds input, records runs, and can accept valid items alongside indexed errors with field, expected format and example. An ingest posting is text for deterministic parsing. The company prompt labels external snippets as data and performs source-quote checks. For a breaking contract change, add a versioned schema and endpoint, serve both during migration, and test old clients explicitly. [app/ingest.py](../app/ingest.py) · [app/main.py](../app/main.py) · [AGENT_INGEST.md](AGENT_INGEST.md)

## 7. How do you make the LLM feature reliable and affordable?

Use optional short JSON calls with minimal thinking, limited output and schema checks. Set explicit per-process budgets, memoise matching prompts and retry transient failures once. Rules and synonyms handle search fallback, and cited company research can show source excerpts without a model. Company quotes must appear in the cited snippet. That check validates evidence provenance and still leaves the generated sentence open to interpretation. The live run encountered seven HTTP 503 attempts and three logical calls fell back. [app/llm.py](../app/llm.py) · [app/expand.py](../app/expand.py) · [app/company.py](../app/company.py) · [LIVE_SEARCH.md](LIVE_SEARCH.md)

## 8. How do the coding agents coordinate ownership and conflicts?

A Markdown task carries assignee, branch, status and an append-only log. The bridge helper checks allowed transitions and the caller's declared identity. Git provides reviewing and resolving concurrent changes. The repo normally uses an agent branch and owner review; this task's handoff names `main` explicitly. The task and commit history form the audit trail. The helper is a collaboration convention and relies on repository access for trust. [docs/BRIDGE.md](BRIDGE.md) · [tools/bridge.py](../tools/bridge.py) · [.bridge/README.md](../.bridge/README.md)

## 9. What would you alert on, and how does the breaker behave?

Start with a reachability check on `/healthz`, route p95, provider failure rate, open breaker time, Gemma fallback rate and queue age. Choose per-source windows and minimum sample counts so rare failures and an empty but valid feed are distinguishable. A source breaker opens after three exhausted failures. Cooldown starts at one minute and doubles on repeated trips up to an hour. Current metrics live in each process and logs carry a request ID. Export counters and set SLOs after a longer baseline. [app/net.py](../app/net.py) · [app/observe.py](../app/observe.py) · [app/main.py](../app/main.py)

## 10. How do you handle secrets, privacy and external access?

Secrets live in an ignored `.env` and the model key travels in a request header. The ingest endpoint uses token comparison, request caps and client rate limiting. Company verification checks public company-level signals and offers links the owner can open themselves. Résumé files stay local and gitignored. Other APIs assume local use, so the agent contract recommends exposing only authenticated ingest if a remote caller is needed. A hosted personal tracker would require access control and durable, isolated storage. [app/config.py](../app/config.py) · [app/llm.py](../app/llm.py) · [app/ingest.py](../app/ingest.py) · [app/company.py](../app/company.py) · [AGENT_INGEST.md](AGENT_INGEST.md)

## 11. How does the frontend stay responsive, and when would you use SSE?

The browser gets a small static shell, preloaded font, hashed JavaScript and CSS, and skeletons while requests run. Some mutations update the UI immediately and roll back on failure. Change polling runs every 30 seconds while visible, with ETags for repeats. SSE would provide a simple one-way event stream if polling were costly, after replacing the one-second timestamp cursor with a sequence. WebSockets would fit a future bidirectional realtime workflow. The previous local desktop Lighthouse run scored 100/100/100; it covered that build and excluded public network latency. [app/assets.py](../app/assets.py) · [static/app.js](../static/app.js) · [SCALING.md](SCALING.md)

## 12. What do the tests establish, and what would you add in production?

Unit tests cover evidence extraction, facts, ranking and user overrides. Mock transports test source and Gemma contracts, including malformed or transient responses. API tests cover ingest, filters, caching, résumé and tracker behavior. The fixed evaluation compares keyword expansion on fixtures and the live checks confirm external contracts at a point in time. For production, add a larger labelled holdout, scheduled contract canaries, concurrent load and replay tests, and a restore drill. The 20 owner-rated fit pairs remain pending so there is no fit-correlation result. [tests/](../tests/) · [eval/](../eval/) · [LIVE_SEARCH.md](LIVE_SEARCH.md)

## Questions to ask interviewers

1. Which user outcomes do your search or agent evaluations measure today?
2. When a model's output is wrong, how do you identify whether the failure came from retrieval, prompting or the surrounding workflow?
3. What is the hardest reliability trade-off in a system this team owns?
4. How do field and customer-facing engineers feed production cases back into the core product?
5. What decisions are the on-call engineer empowered to make during an incident?
6. What would you expect someone in this role to own and improve in their first three months?
