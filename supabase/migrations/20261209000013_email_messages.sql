-- Candidates' email replies (via Cloudflare Email Routing) and the agent's email answers: the email twin of
-- whatsapp_messages. HR reads them; only the API writes.
create table public.email_messages (
  id bigserial primary key,
  external_id text unique,  -- the inbound Message-ID: a redelivery creates nothing new
  direction text not null check (direction in ('in', 'out')),
  address text not null,  -- the candidate's address, lower case
  application_id uuid references public.applications (id) on delete set null,
  subject text,
  body text not null,
  at timestamptz not null default now()
);
create index email_messages_address_idx on public.email_messages (address, at);
create index email_messages_application_idx on public.email_messages (application_id, at);
alter table public.email_messages enable row level security;
create policy email_messages_select on public.email_messages for select to authenticated using (true);
