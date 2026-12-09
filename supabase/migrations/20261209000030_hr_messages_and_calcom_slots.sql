-- 6 Dec 2026.
-- 1) Who wrote an outgoing message: 'hr' (HR's reply, or HR's message through Agent HR) or null (the agent / system).
--    The candidate agent reads HR's messages as HR's, so a question HR answered is not forwarded to HR again.
alter table public.whatsapp_messages add column if not exists sent_by text check (sent_by in ('hr'));
alter table public.email_messages add column if not exists sent_by text check (sent_by in ('hr'));
-- 2) The job's Cal.com event type and the schedule that opens it only at the job's free interview slots.
alter table public.jobs
  add column if not exists calcom_event_type_id bigint,
  add column if not exists calcom_schedule_id bigint;
