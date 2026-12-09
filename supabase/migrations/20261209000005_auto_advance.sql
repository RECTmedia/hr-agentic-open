-- Per job, the agent contacts strong matches automatically; HR can still review or approve with one click.
alter table public.jobs add column auto_advance boolean not null default false;
