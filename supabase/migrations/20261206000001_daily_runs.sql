-- Phase 3c: the morning agent run and the morning email. Server-only, like the chat tables: RLS on with no policy
-- plus no grants. One row per date is the lock that stops a second run or a second email on the same day.

create table public.agent_runs (
  run_date date primary key,
  status text not null default 'running' check (status in ('running', 'done', 'failed')),
  summary text,
  tool_calls int not null default 0,
  tokens_in int not null default 0,
  tokens_out int not null default 0,
  error text,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);

create table public.daily_emails (
  run_date date primary key,
  status text not null default 'sending' check (status in ('sending', 'sent', 'failed')),
  recipients int,
  error text,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);

-- A card now belongs to a chat session (made by a user) or to a morning run (made by the agent).
alter table public.pending_actions
  alter column session_id drop not null,
  alter column created_by drop not null,
  add column agent_run_date date references public.agent_runs (run_date) on delete cascade,
  add constraint pending_actions_session_or_run check (session_id is not null or agent_run_date is not null);
create index pending_actions_agent_run_date_idx on public.pending_actions (agent_run_date);

alter table public.agent_runs enable row level security;
alter table public.daily_emails enable row level security;

revoke all on public.agent_runs, public.daily_emails from anon, authenticated;
