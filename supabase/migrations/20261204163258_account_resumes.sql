create table public.account_resumes (
    user_id uuid primary key references auth.users (id) on delete cascade,
    revision uuid not null,
    profile jsonb not null check (jsonb_typeof(profile) = 'object')
);

alter table public.account_resumes enable row level security;
revoke all on public.account_resumes from public, anon, authenticated;
grant select, insert, update, delete on public.account_resumes to authenticated;

create policy "Read own resume" on public.account_resumes
    for select to authenticated using ((select auth.uid()) = user_id);
create policy "Create own resume" on public.account_resumes
    for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "Update own resume" on public.account_resumes
    for update to authenticated using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);
create policy "Delete own resume" on public.account_resumes
    for delete to authenticated using ((select auth.uid()) = user_id);
