-- Auto-approval & interview slot reservation settings:
-- 1) every job contacts matching candidates by itself (the on/off switch is gone from the screen);
-- 2) after the candidate answers, code or the agent decides whether to approve and invite without HR;
-- 3) interview slots are entered in the app; candidates pick one by WhatsApp or email.
update public.jobs set auto_advance = true, auto_level = 'longgar';

alter table public.applications add column decision_note text;  -- why the agent approved, or why HR must decide

create table public.interview_slots (
  id uuid primary key default gen_random_uuid(),
  job_id uuid not null references public.jobs (id) on delete cascade,
  start_at timestamptz not null,
  end_at timestamptz not null check (end_at > start_at),
  application_id uuid references public.applications (id) on delete set null,  -- null: still free
  created_at timestamptz not null default now(),
  unique (job_id, start_at)
);
create index interview_slots_free_idx on public.interview_slots (job_id, start_at) where application_id is null;
alter table public.interview_slots enable row level security;
create policy interview_slots_select on public.interview_slots
  for select to authenticated using (exists (select 1 from public.profiles p where p.id = auth.uid()));
revoke all on public.interview_slots from anon;
grant select on public.interview_slots to authenticated;
