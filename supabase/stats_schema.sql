-- Review-only SQL for an isolated trial project; no migration has been applied.
begin;
create table if not exists public.sokurank_trial_stats (
 scope text primary key check (scope = 'trial'),
 generated_at timestamptz not null,
 players jsonb not null check (jsonb_typeof(players)='array' and jsonb_array_length(players)<=1000),
 history jsonb not null check (jsonb_typeof(history)='array' and jsonb_array_length(history)<=200),
 characters jsonb not null check (jsonb_typeof(characters)='array' and jsonb_array_length(characters)<=40000)
);
alter table public.sokurank_trial_stats enable row level security;
revoke all on public.sokurank_trial_stats from public, anon, authenticated;
grant select on public.sokurank_trial_stats to anon, authenticated;
grant select, insert, update on public.sokurank_trial_stats to service_role;
drop policy if exists trial_stats_public_read on public.sokurank_trial_stats;
create policy trial_stats_public_read on public.sokurank_trial_stats for select to anon, authenticated using (scope='trial');
-- Prevent a delayed older snapshot from replacing a newer one. No SECURITY DEFINER.
create or replace function public.sokurank_stats_no_stale() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
 if new.generated_at < old.generated_at then return old; end if;
 return new;
end; $$;
revoke execute on function public.sokurank_stats_no_stale() from public, anon, authenticated;
grant execute on function public.sokurank_stats_no_stale() to service_role;
drop trigger if exists reject_stale_stats on public.sokurank_trial_stats;
create trigger reject_stale_stats before update on public.sokurank_trial_stats
for each row execute function public.sokurank_stats_no_stale();
commit;
