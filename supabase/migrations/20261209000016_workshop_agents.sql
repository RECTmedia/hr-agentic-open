-- Practice mode: Manager + 2 workers (workshop-ai/). Only written when WORKSHOP_W9_ENABLED=true;
-- empty everywhere else. One row per application and task keeps an invite or a brief from being made twice.
create table public.workshop_agent_tasks (
  id uuid primary key default gen_random_uuid(),
  application_id uuid not null references public.applications (id) on delete cascade,
  worker text not null check (worker in ('penilai_cv', 'penjadwal')),
  task text not null check (task in ('ringkas_screening', 'link_undangan', 'bahan_wawancara')),
  status text not null default 'menunggu' check (status in ('menunggu', 'bekerja', 'menunggu_booking', 'selesai', 'gagal')),
  summary text,
  fallback text check (fallback in ('berhasil', 'gagal')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (application_id, task)
);

-- Append-only: what the Manager delegated and what each worker did. No prompts, no chain-of-thought, no credentials.
create table public.workshop_agent_events (
  id bigint generated always as identity primary key,
  task_id uuid not null references public.workshop_agent_tasks (id) on delete cascade,
  actor text not null check (actor in ('manager', 'worker', 'app')),
  kind text not null check (kind in ('delegated', 'started', 'completed', 'failed', 'fallback')),
  summary text,
  at timestamptz not null default now()
);
create index workshop_agent_events_task_idx on public.workshop_agent_events (task_id, at);

alter table public.workshop_agent_tasks enable row level security;
alter table public.workshop_agent_events enable row level security;
create policy workshop_agent_tasks_select on public.workshop_agent_tasks
  for select to authenticated using (exists (select 1 from public.profiles p where p.id = auth.uid()));
create policy workshop_agent_events_select on public.workshop_agent_events
  for select to authenticated using (exists (select 1 from public.profiles p where p.id = auth.uid()));
revoke all on public.workshop_agent_tasks, public.workshop_agent_events from anon;
grant select on public.workshop_agent_tasks, public.workshop_agent_events to authenticated;
