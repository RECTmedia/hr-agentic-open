-- 6 Dec 2026: the time of each chat message, shown on its bubble. Message id (the agent's saved history) -> ISO time.
-- Chats from before this have no times; their bubbles show none.
alter table public.chat_sessions add column if not exists message_times jsonb not null default '{}'::jsonb;
