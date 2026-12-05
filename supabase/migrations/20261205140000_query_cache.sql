-- Shared search cache: one row per distinct search (word order and plurals ignored), for every user and server.
-- It keeps the model's reading of the words, the query embedding and the postings found (before anyone's filters),
-- so a repeat or same-meaning search (cosine >= 0.94) skips both model calls. Server-only (service_role).
create table public.query_cache (
    key text primary key,                -- sorted, singular words of the search ("intern ml remote")
    query text not null,                 -- the words as first typed
    understanding jsonb,                 -- {"keywords": [...], "source": "llm"|"synonym_map", "model", "llm_filters"}
    embedding text,                      -- base64 int8 query vector (256 dims, gemini-embedding-2)
    job_ids jsonb not null default '[]', -- job_index ids found, best first (up to 300)
    created_at timestamptz not null default now(),
    checked_at timestamptz not null default now(),   -- feed postings re-checked when this is over 12 hours old
    hits int not null default 0
);
create index query_cache_recent on public.query_cache (created_at desc) where embedding is not null;

alter table public.query_cache enable row level security;
revoke all on public.query_cache from public, anon, authenticated;
grant select, insert, update, delete on public.query_cache to service_role;
