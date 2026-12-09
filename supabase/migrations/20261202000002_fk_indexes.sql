create index if not exists applications_job_id_idx on applications(job_id);
create index if not exists applications_candidate_id_idx on applications(candidate_id);
create index if not exists stage_events_application_id_idx on stage_events(application_id);
