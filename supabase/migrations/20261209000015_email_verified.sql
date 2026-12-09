-- Whether Cloudflare verified an inbound email's sender (DMARC or DKIM pass). Unverified mail is kept for HR to read,
-- never acted on by the agent and never shown to it.
alter table public.email_messages add column verified boolean not null default true;
