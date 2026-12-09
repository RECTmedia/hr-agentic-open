-- Pay, place and working hours of a job. Not part of the checklist and never scored: the candidate confirms them.
alter table jobs
  add column salary_min int check (salary_min >= 0),  -- rupiah per month
  add column salary_max int check (salary_max >= 0),
  add column show_salary boolean not null default false,  -- whether the candidate's form shows the range
  add column location text,
  add column work_schedule text,
  add constraint jobs_salary_range check (salary_min is null or salary_max is null or salary_min <= salary_max);
