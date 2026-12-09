-- 6 Dec 2026: HR can take a candidate's conversation over from the agent (WhatsApp and email alike).
-- agent: the agent answers. waiting_hr: the agent handed it over (it could not answer, or HR must decide) and HR has
-- not written yet. hr: HR wrote to the candidate. While not "agent", the agent stays silent, except once per 12 hours
-- after the candidate's last message when HR has not replied (the hourly job). After 3 quiet days, or when the
-- candidate moves to a step the agent handles (confirming, interview_invited), it goes back to the agent.
alter table public.candidates
  add column if not exists conversation text not null default 'agent' check (conversation in ('agent', 'waiting_hr', 'hr')),
  add column if not exists hr_since timestamptz,          -- when it left the agent
  add column if not exists hr_notified_at timestamptz,    -- when HR was emailed about it
  add column if not exists hr_replied_at timestamptz,     -- HR's latest message to the candidate
  add column if not exists agent_fallback_at timestamptz, -- the agent's latest answer while HR handles it
  add column if not exists last_in_at timestamptz;        -- the candidate's latest message
create index if not exists candidates_conversation_idx on public.candidates (conversation) where conversation <> 'agent';
