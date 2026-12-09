-- Candidate outreach state, tracked separately from the pipeline stage. Null = not contacted yet.
alter table applications
  add column contact_state text check (contact_state in ('sent', 'answered', 'no_response', 'wants_hr', 'unreachable'));
