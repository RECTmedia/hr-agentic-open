-- Phase 2 schema: interview scheduling via Cal.com. The API writes with the database owner role
-- (bypasses RLS), so the new tables get SELECT policies only (calcom_events: none, server only).

alter table public.applications drop constraint applications_stage_check;
alter table public.applications add constraint applications_stage_check check (stage in (
  'screening', 'needs_review', 'rejected_pending', 'rejected', 'shortlisted',
  'interview_invited', 'interview_booked', 'offer'
));
alter table public.applications add column brief jsonb;
alter table public.applications add column brief_error text check (brief_error in ('failed_checks', 'unreadable'));

alter table public.jobs add column interview_link text;

create table public.interviews (
  id uuid primary key default gen_random_uuid(),
  application_id uuid not null references public.applications (id) on delete cascade,
  calcom_uid text not null unique,
  start_at timestamptz not null,
  end_at timestamptz,
  meeting_url text,
  status text not null default 'booked' check (status in ('booked', 'cancelled')),
  notes text,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
create index interviews_application_id_idx on public.interviews (application_id);

create table public.reminders (
  application_id uuid references public.applications (id) on delete cascade,
  stage text not null,
  sent_at timestamptz default now(),
  primary key (application_id, stage)
);

create table public.calcom_events (
  id uuid primary key default gen_random_uuid(),
  body_sha256 text not null unique,
  trigger text,
  payload jsonb not null,
  application_id uuid,
  result text,
  received_at timestamptz default now()
);

alter table public.interviews enable row level security;
alter table public.reminders enable row level security;
alter table public.calcom_events enable row level security;

create policy interviews_select on public.interviews
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy reminders_select on public.reminders
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));

revoke all on public.interviews, public.reminders, public.calcom_events from anon;

-- Home counts. "interview" = shortlisted, invited, or booked but the latest interview is still ahead
-- or cancelled; "ceo_decision" = booked and that interview has started.
drop view public.job_stats;
create view public.job_stats with (security_invoker = true) as
select
  a.job_id,
  count(*) filter (where a.stage in ('screening', 'needs_review'))::int as review,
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
