-- Per-job counts for Home. Reading every application from the browser stops at PostgREST's
-- 1000-row limit without an error; this view returns one row per job instead.
-- security_invoker: the caller's RLS on applications applies, so only staff see counts.
create view public.job_stats with (security_invoker = true) as
select
  job_id,
  count(*) filter (where stage in ('screening', 'needs_review'))::int as review,
  count(*) filter (where stage = 'shortlisted')::int as shortlisted,
  max(greatest(created_at, updated_at)) as last_activity
from public.applications
group by job_id;

revoke all on public.job_stats from anon;
grant select on public.job_stats to authenticated;
