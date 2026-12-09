-- 6 Dec 2026: the chat agent's new cards (interview slots, cancelling or moving an interview, a message to a
-- candidate, an interview result, tying an unknown sender to a candidate).
alter table public.pending_actions drop constraint pending_actions_kind_check;
alter table public.pending_actions add constraint pending_actions_kind_check check (kind in (
  'reject', 'resend_invite', 'resend_confirmation', 'draft_job', 'add_to_job', 'upload_cvs', 'portal_import',
  'reject_selected', 'request_confirmation', 'approve', 'notify_rejections', 'job_settings', 'job_status', 'add_contact',
  'edit_checklist', 'auto_recruit', 'add_slots', 'cancel_interview', 'send_message', 'interview_result', 'link_contact'
));
