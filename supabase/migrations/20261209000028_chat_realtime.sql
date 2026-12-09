-- 6 Dec 2026: the Agent HR chat is live. Realtime sends a change only to a signed-in user whose select policy allows the
-- row, so each user may read their own chats and cards (a morning card, which has no owner, any HR user). The API still
-- does all writing; these grants are read-only.
grant select on public.chat_sessions, public.pending_actions to authenticated;

drop policy if exists chat_sessions_select_own on public.chat_sessions;
create policy chat_sessions_select_own on public.chat_sessions
  for select using (user_id = auth.uid());

drop policy if exists pending_actions_select_own on public.pending_actions;
create policy pending_actions_select_own on public.pending_actions
  for select using (
    created_by = auth.uid()
    or (agent_run_date is not null and exists (select 1 from public.profiles p where p.id = auth.uid() and p.role = 'hr'))
  );

do $$
declare t text;
begin
  if not exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    raise notice 'no supabase_realtime publication: the chat still works without live updates';
    return;
  end if;
  foreach t in array array['chat_sessions', 'pending_actions'] loop
    if not exists (select 1 from pg_publication_tables where pubname = 'supabase_realtime' and schemaname = 'public' and tablename = t) then
      execute format('alter publication supabase_realtime add table public.%I', t);
    end if;
  end loop;
end $$;
