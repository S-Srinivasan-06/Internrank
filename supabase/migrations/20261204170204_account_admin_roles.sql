create table public.account_admin_roles (
    user_id uuid primary key references auth.users (id) on delete cascade
);

alter table public.account_admin_roles enable row level security;
revoke all on public.account_admin_roles from public, anon, authenticated;
grant select on public.account_admin_roles to authenticated;

create policy "Read own admin membership" on public.account_admin_roles
    for select to authenticated using ((select auth.uid()) = user_id);
