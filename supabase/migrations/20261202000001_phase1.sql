-- Phase 1 schema. The API writes with the database owner role (bypasses RLS),
-- so tables get SELECT policies only.

create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  role text not null check (role in ('hr', 'ceo')),
  full_name text
);

create table public.jobs (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  kualifikasi text not null,
  persona text not null,
  checklist jsonb,
  status text not null default 'draft' check (status in ('draft', 'open', 'closed')),
  locked_at timestamptz,
  created_by uuid references public.profiles (id),
  created_at timestamptz default now()
);

create table public.candidates (
  id uuid primary key default gen_random_uuid(),
  name text,
  email text,
  phone text,
  profile jsonb,
  created_at timestamptz default now()
);

create unique index candidates_email_lower_key on public.candidates (lower(email)) where email is not null;

create table public.applications (
  id uuid primary key default gen_random_uuid(),
  job_id uuid not null references public.jobs (id),
  candidate_id uuid references public.candidates (id), -- null until screened
  stage text not null check (stage in ('screening', 'needs_review', 'rejected_pending', 'rejected', 'shortlisted')),
  cv_path text not null,
  cv_filename text not null,
  cv_mime text not null,
  screen jsonb,
  skills_score int,
  experience_score int,
  recommendation text check (recommendation in ('shortlist', 'maybe', 'reject')),
  ai_error text check (ai_error in ('unreadable', 'failed_checks')),
  rejection_sent_at timestamptz,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

create table public.stage_events (
  id bigserial primary key,
  application_id uuid not null references public.applications (id) on delete cascade,
  from_stage text,
  to_stage text not null,
  by_user uuid references public.profiles (id),
  at timestamptz not null default now()
);

create table public.ai_runs (
  id bigserial primary key,
  job_id uuid,
  application_id uuid,
  step text not null,
  model text not null,
  ok boolean not null,
  output jsonb,
  error text,
  at timestamptz default now()
);

insert into storage.buckets (id, name, public) values ('cvs', 'cvs', false);

alter table public.profiles enable row level security;
alter table public.jobs enable row level security;
alter table public.candidates enable row level security;
alter table public.applications enable row level security;
alter table public.stage_events enable row level security;
alter table public.ai_runs enable row level security;

create policy profiles_select_own on public.profiles
  for select using (id = auth.uid());

create policy jobs_select on public.jobs
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy candidates_select on public.candidates
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy applications_select on public.applications
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy stage_events_select on public.stage_events
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy ai_runs_select on public.ai_runs
  for select using (exists (select 1 from public.profiles p where p.id = auth.uid()));
