-- Tracks what every AI call cost, and which checklist version a CV was scored against.
alter table public.ai_runs
  add column input_tokens int,
  add column output_tokens int,
  add column cost_usd numeric(10, 6);
create index ai_runs_job_id_idx on public.ai_runs (job_id);

alter table public.jobs add column checklist_version int not null default 1;
alter table public.applications add column checklist_version int;
