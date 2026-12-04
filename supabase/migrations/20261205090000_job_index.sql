-- Shared job index: filled by the background refresh (POST /api/cron/refresh), read by every search.
-- Server-only (service_role); browsers never read these tables directly.
create table public.job_index (
    id text primary key,                 -- sha1(canonical url)[:16]
    card jsonb not null,                 -- title, company, url, source, facts, pay, deadline, location...
    search_text text not null,           -- title + company + first ~1500 chars, for BM25
    body text not null,                  -- full posting text (detail page only)
    embedding text,                      -- base64 int8 vector (256 dims, gemini-embedding-001)
    content_hash text not null,
    first_seen timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    gone_at timestamptz                  -- set when its source stops listing it
);
create index job_index_live on public.job_index (gone_at) where gone_at is null;

create table public.job_index_meta (
    id int primary key default 1 check (id = 1),
    version bigint not null,
    built_at timestamptz not null,
    stats jsonb not null default '{}'::jsonb
);

alter table public.job_index enable row level security;
alter table public.job_index_meta enable row level security;
revoke all on public.job_index, public.job_index_meta from public, anon, authenticated;
grant select, insert, update, delete on public.job_index, public.job_index_meta to service_role;
