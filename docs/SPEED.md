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
- With `SUPABASE_URL` and a secret key: run `supabase/migrations/20261205090000_job_index.sql`, set `CRON_SECRET`, and
  call `POST /api/cron/refresh` (Bearer `CRON_SECRET`) every 10 minutes from any scheduler.
- Without them (serverless): each instance builds its own index in `/tmp` on first use (about 12 s cold, tested
  locally in hosted mode), rebuilds after 15 minutes, and searches by keywords only (no embeddings).

## Limits
- The free embedding tier allows 100 texts a minute, so a refresh embeds at most 60 new postings; the rest follow.
- Gemma sometimes times out or answers "high demand"; search falls back to rules and Ask says the model is unavailable.
