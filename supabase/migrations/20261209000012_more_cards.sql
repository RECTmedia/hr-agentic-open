-- More assistant cards: reject any chosen candidates, ask/approve/invite, send rejection notices, job settings,
-- open or close a job, and add a candidate's contact.
alter table public.pending_actions drop constraint pending_actions_kind_check;
alter table public.pending_actions add constraint pending_actions_kind_check check (kind in (
  'reject', 'resend_invite', 'resend_confirmation', 'draft_job', 'add_to_job', 'upload_cvs', 'portal_import',
  'reject_selected', 'request_confirmation', 'approve', 'notify_rejections', 'job_settings', 'job_status', 'add_contact'
));
