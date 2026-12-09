-- 8 Dec 2026: the agent asks before handing a conversation to HR ("Mau saya teruskan ke tim HR, Kak?"), unless the
-- candidate asked for HR. hr_offer_*: the question waiting for that yes. hr_reason: why it went to HR, shown to HR.
alter table public.candidates
  add column if not exists hr_offer_at timestamptz,
  add column if not exists hr_offer_reason text,
  add column if not exists hr_reason text;
