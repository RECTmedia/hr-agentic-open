-- Applications that arrive automatically from an external job portal.
alter table public.applications
  add column source text not null default 'upload' check (source in ('upload', 'portal', 'whatsapp')),
  add column external_id text,  -- the portal's id for this application: a resend creates nothing new
  add column contact_override jsonb,  -- name/email/phone the candidate typed on the portal; wins over the CV
  add column consent_at timestamptz;  -- when the candidate agreed to the use of their data
create unique index applications_source_external_id_key on public.applications (source, external_id) where external_id is not null;

alter table public.jobs add column external_ref text;  -- the portal's id for this job, if it sends one
create unique index jobs_external_ref_key on public.jobs (external_ref) where external_ref is not null;
