-- Realtime (5 Dec 2026): the web app listens for changes to these tables and re-reads the page, instead of waiting for
-- a reload. Supabase Realtime sends a change only to signed-in users whose select policy allows that row.
do $$
declare t text;
begin
  if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    raise notice 'no supabase_realtime publication: realtime skipped, pages still work without live updates';
    return;
  end if;
  foreach t in array array['applications', 'confirmations', 'interviews', 'interview_slots', 'jobs', 'stage_events',
                           'whatsapp_messages', 'email_messages'] loop
    if not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = t) then
      execute format('alter publication supabase_realtime add table public.%I', t);
    end if;
  end loop;
end $$;
