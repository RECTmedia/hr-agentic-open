# /karir Web Chat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A WhatsApp-style chat in the bottom right of every /karir page, for candidates logged in with an emailed passcode or a password, answered by the existing candidate agent.

**Architecture:** Candidate login lives in the API (own tables, never Supabase Auth). The chat is a third `candidate_chat.Channel` keyed by the candidate's email; it stores messages in `email_messages` with `via='web'` and sends no mail, so HR's existing email views show it. The web widget polls.

**Tech Stack:** FastAPI + psycopg (api), Postgres migration (supabase/migrations), Next.js client component (web).

**Spec:** `docs/superpowers/specs/2026-12-10-karir-web-chat-design.md`

## Global Constraints

- Candidates are never Supabase Auth users; staff auth (`app.auth`), RLS policies and signup settings are untouched.
- Passcode: 6 digits, valid 10 minutes, 5 wrong tries kill it, at most one new code per email per 60 s. Only sha256 stored.
- Password: `hashlib.scrypt`, random 16-byte salt, `hmac.compare_digest`, min 8 chars; 5 wrong in 15 min locks password login for that email for 15 min.
- Session: random `secrets.token_urlsafe(32)`, only sha256 stored, 30 days.
- Email goes through `email.send_email` (SMTP / Mailtarget); no new provider code, no new dependency.
- Copy in Indonesian, semi-formal, like the rest of /karir.
- Migration must be safe on production as-is (API applies it on start; a failure keeps the API down).

## Review Focus

1. Login error must not reveal whether an email has a password or has applied: one message for wrong email/code/password.
2. A session for a@x must never read or post as b@x: every chat route derives the email from the token, never from the body.
3. Unconfigured email (no SMTP_HOST and no RESEND_API_KEY): `/karir/auth/code` answers 503 with a clear sentence, not a 500.
4. Upper/lower case and spaces in the email (`" Sari@Example.org "`) land on the same account and the same conversation.
5. A candidate who said STOP: posting still stores the message (HR sees it) but the agent stays silent, same as email.

---

### Task 1: Candidate login (migration, db helpers, auth routes)

**Files:**
- Create: `supabase/migrations/20261211000034_karir_chat.sql`
- Create: `api/app/karir_chat.py` (router `/karir`, auth part)
- Modify: `api/app/main.py` (include router), `api/tests/conftest.py` (`TRUNCATE_TABLES` += new tables)
- Test: `api/tests/test_karir_chat.py`

**Interfaces:**
- Produces: `karir_chat.router`; `async def candidate_email(authorization: str | None = Header(None)) -> str` (FastAPI dependency, 401 "Silakan masuk lagi." when missing/expired); helpers `hash_password(pw) -> str`, `check_password(pw, stored) -> bool`.

Migration:
```sql
create table public.candidate_login_codes (email text primary key, code_hash text not null, expires_at timestamptz not null,
  tries int not null default 0, sent_at timestamptz not null default now());
create table public.candidate_passwords (email text primary key, password_hash text not null, fails int not null default 0,
  locked_until timestamptz, updated_at timestamptz not null default now());
create table public.candidate_sessions (token_hash text primary key, email text not null, expires_at timestamptz not null);
alter table ... enable row level security;  -- all three, no policies
alter table public.email_messages add column if not exists via text not null default 'email' check (via in ('email', 'web'));
```

- [ ] **Step 1: Write failing tests** in `api/tests/test_karir_chat.py` (fixture `codes` monkeypatches `email.send_email` to record `(to, body)` and sets `settings.smtp_host="x"`):
  - `test_code_login_creates_a_session`: POST `/karir/auth/code` {"email": " Sari@Example.org "} → 200; the code in the recorded body (regex `\b\d{6}\b`) logs in via POST `/karir/auth/login` {"email": "sari@example.org", "code": c} → 200 with `token`; GET `/karir/chat` with it → 200.
  - `test_wrong_code_five_times_kills_it`: 5 wrong → 401 each; then the right code → 401.
  - `test_second_code_within_a_minute_is_refused`: second POST → 429.
  - `test_no_email_sender_is_503`: `smtp_host=""`, `resend_api_key=""` → 503.
  - `test_password_login_after_setting_it`: code login, POST `/karir/auth/password` {"password": "rahasia123"} → 200; login {"email","password"} → token; short password → 422.
  - `test_unknown_email_and_wrong_password_answer_the_same`: both 401 with identical `detail`.
  - `test_password_locks_after_five_failures`: 5 wrong → 401; right one → 429.
  - `test_logout_ends_the_session`: after POST `/karir/auth/logout`, GET `/karir/chat` → 401.
- [ ] **Step 2: Run** `cd api && pytest tests/test_karir_chat.py -q` → FAIL (404s).
- [ ] **Step 3: Apply the migration locally** (docker psql, record in `supabase_migrations.schema_migrations`, `notify pgrst`), then implement `karir_chat.py` auth routes and `candidate_email`. Email normalised with `email_validator.validate_email(..., check_deliverability=False).normalized.lower()`. Code email subject "Kode masuk {company}", body names the code and its 10 minutes.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** `feat(karir): candidate login with emailed code or password`.

### Task 2: Web channel and chat routes

**Files:**
- Modify: `api/app/candidate_chat.py` (add `web_channel`), `api/app/karir_chat.py` (chat routes), `api/app/db.py` (`log_email` gains `via: str = "email"`; new `karir_messages(address, after_id) -> list[dict]`)
- Test: `api/tests/test_karir_chat.py`

**Interfaces:**
- Consumes: `candidate_email` (Task 1); `main.keep_chat_cv`, `main._answer_later` (import inside the handler: main imports karir_chat).
- Produces: `candidate_chat.web_channel(address: str) -> Channel` (name `"chat web"`, so `chat_apply.channel_code` gives `"email"`); `say` checks `db.email_opted_out` unless stop_ack, then `db.log_email("out", address, text, app_id, via="web")`; all other fields as `email_channel`.
- Routes: `GET /karir/chat?after=<int>` → `{"email", "messages": [{id, direction, body, at, hr}]}` (all `email_messages` for the address, `verified` only, oldest first, at most 200); `POST /karir/chat` {"text" 1..2000} → 202, logs inbound `via='web'`, schedules `_answer_later("Web", email, partial(candidate_chat.converse, web_channel(email), text))`; `POST /karir/chat/cv` multipart `file` (≤ `MAX_CV_BYTES`) → 202, logs inbound `"[CV] <filename>"`, background: `problem = await keep_chat_cv("email", email, data, filename, None)` then `converse(web_channel(email), "[CV] <filename>", None, problem)`.

- [ ] **Step 1: Write failing tests:**
  - `test_a_message_gets_the_agent_reply`: logged in, monkeypatch `candidate_chat.converse` to call `ch.say("Halo Kak", None)`; POST text → 202; GET → two messages, `direction` "in" then "out", both `via` web in the db, and no email sent.
  - `test_one_candidate_never_sees_another`: messages for a@x; session of b@x → GET returns none of them.
  - `test_after_returns_only_newer`: `?after=<first id>` returns only the second.
  - `test_stop_keeps_the_message_but_no_reply`: real `converse`; POST "STOP" → one inbound stored, one stop reply; next POST "halo" → stored, no new out.
  - `test_cv_upload_too_big_is_413`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the channel, db helpers and routes.
- [ ] **Step 4: Run** `pytest tests/test_karir_chat.py tests/test_email_replies.py tests/test_cv_by_chat.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(karir): web chat channel for the candidate agent`.

### Task 3: Chat widget on /karir

**Files:**
- Create: `web/app/karir/layout.tsx` (children + `<ChatWidget />`), `web/app/karir/chat-widget.tsx` (client)

**Interfaces:** Consumes the routes above via `fetch(`${API}/karir/...`)` with `Authorization: Bearer` from `localStorage["karir_token"]`; 401 clears it.

- [ ] **Step 1: Build the widget:** round green button bottom-right (aria-label "Chat dengan kami"); panel 360×520 (full screen under 480 px) with header (company name, close, "Keluar"); states `email` → `code` (or `password` toggle "Masuk dengan kata sandi") → `chat`; chat: bubbles (in right/green, out left/white, HR prefix "Tim HR"), textarea (Enter sends, Shift+Enter newline), paperclip (PDF/JPG/PNG/WEBP ≤ 10 MB, same check as apply-form), "Atur kata sandi" small form; poll GET every 3 s while open, scroll to bottom on new messages; errors via `apiMessage`-like text.
- [ ] **Step 2: Check** `cd web && npx tsc --noEmit && npm run lint` → clean.
- [ ] **Step 3: Commit** `feat(karir): chat widget on the careers page`.

### Task 4: Local end-to-end check

- [ ] Run full `cd api && pytest -q` → PASS.
- [ ] Start local API + web, open `/karir` in the browser pane, log in with a code (Mailpit or recorded log), send "lowongan apa saja?", see the agent's reply; set a password, log out, log in with it; confirm the conversation shows on HR's side for that email.
