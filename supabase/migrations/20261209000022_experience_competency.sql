-- Experience vs competency evaluation. Seniority and weights are job settings HR changes at any time; a null
-- seniority keeps the contact rule as before (no score gate). The weights jsonb, when set, holds the five part weights.
alter table public.jobs
  add column if not exists seniority text check (seniority in ('junior', 'mid', 'senior', 'manager')),
  add column if not exists weights jsonb,
  add column if not exists contact_min_score int not null default 60 check (contact_min_score between 0 and 100),
  add column if not exists contact_min_coverage int not null default 60 check (contact_min_coverage between 0 and 100);

-- Computed by code from applications.screen->'evaluation' and the job's weights; null for legacy screens.
alter table public.applications
  add column if not exists overall_score int check (overall_score between 0 and 100),
  add column if not exists weight_coverage int check (weight_coverage between 0 and 100),
  add column if not exists eligibility text check (eligibility in ('memenuhi', 'perlu_dicek', 'belum_memenuhi')),
  add column if not exists potential text check (potential in ('high', 'normal', 'unclear'));
