-- Phase 11 trial projection only. Review and apply manually to an isolated project.
-- Single row replaces the entire snapshot atomically, so deleted players do not linger.
begin;
create table if not exists public.sokurank_trial_ranking (
  scope text primary key check (scope = 'trial'),
  generated_at timestamptz not null,
  players jsonb not null check (jsonb_typeof(players) = 'array' and jsonb_array_length(players) <= 1000)
);
alter table public.sokurank_trial_ranking enable row level security;
revoke all on public.sokurank_trial_ranking from public, anon, authenticated;
grant select on public.sokurank_trial_ranking to anon, authenticated;
grant select, insert, update on public.sokurank_trial_ranking to service_role;
drop policy if exists trial_public_read on public.sokurank_trial_ranking;
create policy trial_public_read on public.sokurank_trial_ranking for select to anon, authenticated using (scope = 'trial');
commit;
