-- A card belongs to exactly one owner: a chat session or a morning run. The first check let a card have both or neither.
alter table public.pending_actions
  drop constraint pending_actions_session_or_run,
  add constraint pending_actions_chat_or_run check ((session_id is null) <> (agent_run_date is null));
