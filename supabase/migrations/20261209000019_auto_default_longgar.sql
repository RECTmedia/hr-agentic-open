-- Decision 5 Dec 2026 (user): new jobs start with Jalur otomatis on, level Longgar (contact Rekomendasi kuat and
-- Perlu dicek; never a failed must-have, unreadable CV or AI "reject"). Existing jobs keep what they have.
alter table public.jobs alter column auto_advance set default true;
alter table public.jobs alter column auto_level set default 'longgar';
