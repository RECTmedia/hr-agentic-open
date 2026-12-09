-- Decision 5 Dec 2026: the online meeting room (Google Meet, Zoom) for a job's interviews. A slot a candidate picks
-- by WhatsApp or email gets it as the interview's meeting_url, and the candidate's reply carries it.
alter table public.jobs add column if not exists meeting_link text;

-- The one-card recruitment ("cari 1 kandidat <posisi>"): a new card kind.
alter table public.pending_actions drop constraint pending_actions_kind_check;
alter table public.pending_actions add constraint pending_actions_kind_check check (kind in (
  'reject', 'resend_invite', 'resend_confirmation', 'draft_job', 'add_to_job', 'upload_cvs', 'portal_import',
  'reject_selected', 'request_confirmation', 'approve', 'notify_rejections', 'job_settings', 'job_status', 'add_contact',
  'edit_checklist', 'auto_recruit'
));
