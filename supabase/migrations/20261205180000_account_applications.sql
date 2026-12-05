-- One row per signed-in user: their application tracker, so it follows them between devices.
-- Owner-only (row level security): the server calls it with the user's own token.
create table public.account_applications (
    user_id uuid primary key references auth.users (id) on delete cascade,
    items jsonb not null default '[]' check (jsonb_typeof(items) = 'array'),
    updated_at timestamptz not null default now()
);

alter table public.account_applications enable row level security;
revoke all on public.account_applications from public, anon, authenticated;
grant select, insert, update, delete on public.account_applications to authenticated;

create policy "Read own applications" on public.account_applications
    for select to authenticated using ((select auth.uid()) = user_id);
create policy "Create own applications" on public.account_applications
    for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "Update own applications" on public.account_applications
    for update to authenticated using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);
create policy "Delete own applications" on public.account_applications
    for delete to authenticated using ((select auth.uid()) = user_id);
