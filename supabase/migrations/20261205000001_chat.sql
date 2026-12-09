-- Phase 3a: HR assistant chat. Both tables are server-only: the web reads them through the API, which
-- connects as the database owner (bypasses RLS). RLS on with no policy plus no grants keeps everyone else out.

create table public.chat_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles (id) on delete cascade,
  title text,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
create index chat_sessions_user_updated_idx on public.chat_sessions (user_id, updated_at desc);

create table public.pending_actions (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references public.chat_sessions (id) on delete cascade,
  created_by uuid not null references public.profiles (id),
  kind text not null check (kind in ('reject', 'resend_invite', 'draft_job', 'add_to_job', 'upload_cvs')),
  summary text not null,
  payload jsonb not null,
  status text not null default 'pending' check (status in ('pending', 'running', 'done', 'failed', 'cancelled')),
  result jsonb,
  created_at timestamptz default now(),
  decided_at timestamptz
);
create index pending_actions_session_id_idx on public.pending_actions (session_id);
create index pending_actions_created_by_idx on public.pending_actions (created_by);

alter table public.chat_sessions enable row level security;
alter table public.pending_actions enable row level security;

revoke all on public.chat_sessions, public.pending_actions from anon, authenticated;
