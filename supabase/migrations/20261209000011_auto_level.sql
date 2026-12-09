-- Who the automatic path may contact without HR's click: ketat = Rekomendasi kuat only; longgar = also Perlu dicek
-- (never a CV that fails a must-have, could not be read, or that the AI suggests rejecting).
alter table public.jobs
  add column auto_level text not null default 'ketat' check (auto_level in ('ketat', 'longgar'));
