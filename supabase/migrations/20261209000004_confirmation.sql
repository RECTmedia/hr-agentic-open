-- The candidate confirms interest, pay, place and start date before HR approves "Siap wawancara" (= shortlisted).
alter table public.applications drop constraint applications_stage_check;
alter table public.applications add constraint applications_stage_check check (stage in (
  'screening', 'needs_review', 'rejected_pending', 'rejected', 'confirming', 'shortlisted',
  'interview_invited', 'interview_booked', 'offer', 'withdrawn'
));
alter table public.applications
  add column ready_at timestamptz,  -- when HR approved "Siap wawancara": the billable moment
  add column ready_by uuid references auth.users (id);

create table public.confirmations (
  id uuid primary key default gen_random_uuid(),
  application_id uuid not null unique references public.applications (id) on delete cascade,
  token_hash text unique not null,  -- sha256 of the link token; the raw token is only in the link
  channel text not null default 'email',
  sent_at timestamptz,
  send_after timestamptz,
  expires_at timestamptz not null,
  responded_at timestamptz,
  interest boolean,
  salary_raw text,
  salary_min int check (salary_min >= 0),
  salary_max int check (salary_max >= 0),
  salary_kind text check (salary_kind in ('exact', 'range', 'minimum_wage', 'negotiable', 'unknown')),
  domicile text,
  start_date_text text,
  availability text[],
  wants_hr boolean,
  note text,
  conflicts jsonb,  -- from code, e.g. ["salary_above_range"]; never a reason to reject on its own
  updated_at timestamptz not null default now()
);
alter table public.confirmations enable row level security;
create policy confirmations_select on public.confirmations
  for select to authenticated using (exists (select 1 from public.profiles p where p.id = auth.uid()));
revoke all on public.confirmations from anon;
grant select on public.confirmations to authenticated;

alter table public.pending_actions drop constraint pending_actions_kind_check;
alter table public.pending_actions add constraint pending_actions_kind_check
  check (kind in ('reject', 'resend_invite', 'resend_confirmation', 'draft_job', 'add_to_job', 'upload_cvs'));

drop view public.job_stats;
create view public.job_stats with (security_invoker = true) as
select
  a.job_id,
  count(*) filter (where a.stage in ('screening', 'needs_review'))::int as review,
  count(*) filter (where a.stage = 'confirming')::int as confirming,
  count(*) filter (where a.stage in ('shortlisted', 'interview_invited')
    or (a.stage = 'interview_booked' and not coalesce(li.status = 'booked' and li.start_at <= now(), false)))::int as interview,
  count(*) filter (where a.stage = 'interview_booked' and coalesce(li.status = 'booked' and li.start_at <= now(), false))::int as ceo_decision,
  count(*) filter (where a.stage = 'offer')::int as offer,
  max(greatest(a.created_at, a.updated_at)) as last_activity
from public.applications a
left join lateral (
  select i.status, i.start_at from public.interviews i
  where i.application_id = a.id order by i.created_at desc limit 1
) li on true
group by a.job_id;
revoke all on public.job_stats from anon;
grant select on public.job_stats to authenticated;
