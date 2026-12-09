-- 8 Dec 2026: a slot stayed "Dipilih: <name>" after its candidate left the interview (withdrew, rejected, rescreened):
-- nothing freed it. db.set_stage frees it from now on; this frees the ones already stuck.
update public.interview_slots s set application_id = null
from public.applications a
where a.id = s.application_id and a.stage not in ('interview_booked', 'offer', 'hired') and s.start_at > now();
