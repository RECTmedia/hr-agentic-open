-- Messages from people with no application: HR can mark them handled; they are deleted after 30 days.
alter table public.whatsapp_messages add column handled_at timestamptz;
alter table public.email_messages add column handled_at timestamptz;
