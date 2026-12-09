-- One row per invite sent for one HR action (its request key): a run resumed after a restart sees the invite already
-- went out and does not email or WhatsApp the candidate a second time. An explicit "Kirim ulang link" is a new key.
create table public.invite_sends (
  application_id uuid not null references public.applications (id) on delete cascade,
  request text not null,
  sent_at timestamptz not null default now(),
  primary key (application_id, request)
);
alter table public.invite_sends enable row level security;  -- API only
revoke all on public.invite_sends from anon, authenticated;
