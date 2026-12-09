-- Settings HR changes in the app (Pengaturan), and the card that pulls CVs from the CV portal over MCP.
create table public.app_settings (
  key text primary key,
  value jsonb not null,  -- may hold a secret (the portal's token): only the API reads it, never the browser
  updated_by uuid references public.profiles (id) on delete set null,
  updated_at timestamptz not null default now()
);
alter table public.app_settings enable row level security;  -- no policies: the service role only

alter table public.pending_actions drop constraint pending_actions_kind_check;
alter table public.pending_actions add constraint pending_actions_kind_check
  check (kind in ('reject', 'resend_invite', 'resend_confirmation', 'draft_job', 'add_to_job', 'upload_cvs', 'portal_import'));
