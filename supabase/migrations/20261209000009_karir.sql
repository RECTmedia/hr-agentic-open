-- Candidates apply directly on the public careers page (/karir).
alter table public.applications drop constraint applications_source_check;
alter table public.applications
  add constraint applications_source_check check (source in ('upload', 'portal', 'whatsapp', 'karir'));
