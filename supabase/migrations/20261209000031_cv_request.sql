-- 6 Dec 2026: when screening finds the file is not a CV, the candidate is asked once for their CV by WhatsApp or email.
-- Set while that request is open; the CV they send back replaces the file, is screened again, and clears it.
alter table public.applications add column if not exists cv_requested_at timestamptz;
