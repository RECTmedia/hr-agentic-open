-- 11 Dec 2026: the chat on /karir. Candidates log in with an emailed code or a password, handled by the API only:
-- they are never Supabase Auth users (RLS lets any "authenticated" user read every candidate). RLS on, no policies.
create table if not exists public.candidate_login_codes (
  email text primary key,  -- lower case
  code_hash text not null,  -- sha256 of the 6 digits
  expires_at timestamptz not null,
  tries int not null default 0,
  sent_at timestamptz not null default now()
);
create table if not exists public.candidate_passwords (
  email text primary key,
  password_hash text not null,  -- scrypt$<salt hex>$<hash hex>
  fails int not null default 0,
  locked_until timestamptz,
  updated_at timestamptz not null default now()
);
create table if not exists public.candidate_sessions (
  token_hash text primary key,  -- sha256 of the token the browser keeps
  email text not null,
  expires_at timestamptz not null
);
alter table public.candidate_login_codes enable row level security;
alter table public.candidate_passwords enable row level security;
alter table public.candidate_sessions enable row level security;

-- the web chat is stored with the candidate's email conversation, marked so it is never mailed
alter table public.email_messages add column if not exists via text not null default 'email' check (via in ('email', 'web'));
