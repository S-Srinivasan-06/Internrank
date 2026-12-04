create table public.search_analytics_daily (
    day date not null,
    expansion text not null check (expansion in ('llm', 'synonym_map', 'edited', 'other')),
    searches bigint not null,
    failures bigint not null,
    empty_results bigint not null,
    browse_searches bigint not null,
    source_warning_searches bigint not null,
    total_duration_ms bigint not null,
    primary key (day, expansion)
);

alter table public.search_analytics_daily enable row level security;
revoke all on public.search_analytics_daily from public, anon, authenticated;
grant select, insert, update on public.search_analytics_daily to service_role;

create function public.record_search_analytics(
    expansion_source text,
    failed boolean,
    empty_result boolean,
    browsed boolean,
    source_warning boolean,
    duration_ms integer
)
returns void
language sql
security invoker
set search_path = ''
as $$
    insert into public.search_analytics_daily as daily (
        day, expansion, searches, failures, empty_results, browse_searches,
        source_warning_searches, total_duration_ms
    )
    values (
        (now() at time zone 'UTC')::date, expansion_source, 1, failed::integer,
        empty_result::integer, browsed::integer, source_warning::integer, duration_ms
    )
    on conflict (day, expansion) do update set
        searches = daily.searches + 1,
        failures = daily.failures + excluded.failures,
        empty_results = daily.empty_results + excluded.empty_results,
        browse_searches = daily.browse_searches + excluded.browse_searches,
        source_warning_searches = daily.source_warning_searches + excluded.source_warning_searches,
        total_duration_ms = daily.total_duration_ms + excluded.total_duration_ms;
$$;

revoke execute on function public.record_search_analytics(text, boolean, boolean, boolean, boolean, integer)
    from public, anon, authenticated;
grant execute on function public.record_search_analytics(text, boolean, boolean, boolean, boolean, integer)
    to service_role;
