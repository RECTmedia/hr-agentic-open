-- CV by chat (5 Dec 2026): someone with no waiting application can send a CV by WhatsApp or email and apply through
-- the candidate agent. A CV waits here until they choose a job and consent; with their SIMPAN it stays in the CV bank
-- for future openings; otherwise it is deleted after 7 days.
create table if not exists public.chat_cvs (
  id bigserial primary key,
  channel text not null check (channel in ('whatsapp', 'email')),
  contact text not null,  -- E.164 number or lower-case address
  storage_path text not null,
  mime text not null,
  filename text not null,
  message_id text,
  job_id uuid references public.jobs (id) on delete set null,  -- the job the agent asked consent for
  application_id uuid references public.applications (id) on delete set null,  -- set once it was sent
  keep boolean,  -- CV bank: true once they answered SIMPAN (or YA to an application); otherwise deleted after 7 days
  keep_asked_at timestamptz,  -- the SIMPAN question goes once per CV
  candidate_id uuid references public.candidates (id) on delete set null,  -- the person, once kept
  profile jsonb,  -- skills, years_experience, roles read from a kept CV, for the talent pool
  created_at timestamptz not null default now()
);
create index if not exists chat_cvs_contact_idx on public.chat_cvs (channel, contact, created_at desc);
alter table public.chat_cvs enable row level security;  -- the API's own connection only: no policies

-- MULAI: the candidate's own way back after STOP; kept so HR can see when it happened.
alter table public.candidates add column if not exists opted_in_at timestamptz;

alter table public.applications drop constraint if exists applications_source_check;
alter table public.applications add constraint applications_source_check
  check (source in ('upload', 'portal', 'whatsapp', 'karir', 'email'));
