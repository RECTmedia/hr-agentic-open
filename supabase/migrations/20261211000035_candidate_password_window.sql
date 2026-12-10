-- 11 Dec 2026: wrong passwords count within 15 minutes only; failures from weeks ago no longer add up to a lockout.
alter table public.candidate_passwords add column if not exists failed_at timestamptz;
