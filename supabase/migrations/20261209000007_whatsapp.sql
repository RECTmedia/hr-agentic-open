-- The candidate's phone in E.164 is the first key for "same person"; STOP is remembered; every WhatsApp
-- message in or out is kept (inbound idempotent on the provider's message id).
alter table public.candidates
  add column phone_e164 text,
  add column opted_out_at timestamptz;
create unique index candidates_phone_e164_key on public.candidates (phone_e164) where phone_e164 is not null;

create table public.whatsapp_messages (
  id bigserial primary key,
  external_id text unique,  -- the provider's id for an inbound message; null for ours
  direction text not null check (direction in ('in', 'out')),
  phone_e164 text not null,
  application_id uuid references public.applications (id) on delete set null,
  body text not null,
  at timestamptz not null default now()
);
create index whatsapp_messages_phone_idx on public.whatsapp_messages (phone_e164, at);
create index whatsapp_messages_application_idx on public.whatsapp_messages (application_id, at);
alter table public.whatsapp_messages enable row level security;
create policy whatsapp_messages_select on public.whatsapp_messages
  for select to authenticated using (exists (select 1 from public.profiles p where p.id = auth.uid()));
revoke all on public.whatsapp_messages from anon;
grant select on public.whatsapp_messages to authenticated;
