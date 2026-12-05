# Why search is faster

**Before:** every search called about ten job sources one after another (boards, feeds, a reference list), then asked
the model to re-rank. Measured on the live site on 5 Dec 2026: 4.5 s and 10.7 s per search by API, 27 s once in the browser.

**Now (`app/jobindex.py`):**
1. A background refresh fetches all sources **in parallel** with one overall deadline and builds a shared index
   (912 postings from 37 boards and 4 public feeds; the fetch took 13 s, off the request path).
2. A search contacts **no job source**. The model reads the query and the query embedding is made **at the same time**;
   the model gets 3.5 s, after which local rules answer.
3. Retrieval is in memory: SQLite FTS5 (BM25) plus embedding similarity, fused with Reciprocal Rank Fusion.
   Retrieval itself takes tens of milliseconds.

Measured locally: first search for a query 1.5-4 s (dominated by the model and embedding calls), a repeat 15-40 ms.

## Hosting
- With `SUPABASE_URL` and a secret key: run both files in `supabase/migrations/` (`job_index`, then `query_cache`), set
  `CRON_SECRET` in Vercel and in the GitHub repository secrets. `.github/workflows/refresh-index.yml` then calls
  `POST /api/cron/refresh` every 6 hours and `POST /api/cron/embed` twice, a minute apart.
- Without them (serverless): each instance builds its own index in `/tmp` on first use (about 12 s cold, tested
  locally in hosted mode), rebuilds after 15 minutes, and searches by keywords only (no embeddings).

## Search layers
1. **Shared query cache** (`query_cache`): one row per distinct search, word order and plurals ignored. It stores the
   model's reading (keywords, filters), the query embedding and the postings found before anyone's filters. A repeat
   search skips both model calls (2.1 s to 0.18 s locally). A new search whose embedding is within cosine 0.94 of a
   cached one, and in the same role families, borrows that reading (0.8 s). 0.94 is above the closest different
   searches measured on gemini-embedding-2: "machine learning" vs "data science intern" 0.924, "frontend" vs
   "backend intern" 0.918. Filters always come from the search's own words.
2. **Retrieval** runs again on every search (BM25 + embeddings over the in-memory index, about 50 ms), so postings
   added since the cache row was written are included.
3. **Your preferences** (rules and filters) are applied per user, after retrieval. Sorts: relevance, stipend,
   deadline, newest, duration (read from the posting: "12-week", "3-6 months"), résumé fit.
4. **Freshness**: the 6-hourly refresh re-reads every board and feed. A posting missing from a source that answered
   is marked gone (hidden). A cached search older than 12 hours also asks its feed postings' pages, for at most 2 s;
   only a 404 or 410 counts (a block, rate limit or timeout says nothing). A posting already marked gone and still
   missing at a refresh 5 or more hours later is deleted. Postings from a "newest 300" feed are kept 14 days.

Postgres (pgvector) is worth it for retrieval at tens of thousands of postings; at about 900, the in-memory search
is faster than a network round-trip.

## Limits
- Embeddings (gemini-embedding-2, free tier): 100 texts and 30K tokens a minute, 1000 texts a day. Postings are
  embedded 60 at a time, 180 per scheduled run (720 a day), from their first 1200 characters; cached searches don't
  embed again.
- Gemma 4: 26B and 31B each allow 30 requests a minute and 14,400 a day. The app caps each at 28 and 14,000 and hands a
  failed or over-budget call to the other model.
- Gemma sometimes times out or answers "high demand"; search falls back to rules and Ask says the model is unavailable.
