# Chat on /karir (web channel for the candidate agent)

## Why
Workshop demo: participants see the recruitment agent work in a browser, with no WhatsApp setup.

## Goals
- A chat button in the bottom right of every /karir page. Clicking it opens a WhatsApp-style panel.
- Log in with email + a 6-digit passcode sent to that email, or with email + password (user, 11 Dec 2026). Only a logged-in candidate can chat.
- Register = the first passcode login (it proves the address). Once logged in, the candidate can set a password in the panel; from then on either way works. (My call: no password is ever stored for an unproven address.)
- Same agent as WhatsApp/email: open jobs, apply by sending a CV, confirmation questions, interview slot, hand to HR, STOP/MULAI.
- HR sees these chats where they see email chats (Percakapan, inbox), with nothing to change in the HR UI.

## Non-goals
- Password reset as its own flow: a passcode login then "set password" already does it. Account deletion UI.
- A login path for setups without email sending: the chat says email is not set up.
- Live push (polling is enough for a demo).
- Candidate accounts in Supabase Auth.

## Anti-goals
- A candidate account must never read other candidates' data. Supabase RLS lets any `authenticated` user read everything, so candidates are never Supabase users.
- Staff login and RLS stay untouched.

## Approaches
- **A (picked): candidate login in our API.** Own table, own sessions; web chat is a third `Channel` for `candidate_chat.converse`. Small, isolated.
- B: Supabase Auth with signup on and every RLS policy rewritten to HR-only. Rejected: ~15 policies, each participant changes Supabase settings, one miss leaks all data.
- C: password only. Dropped: needs its own email check anyway. Passcode only (10 Dec) became passcode or password (11 Dec, user).
- Email goes out through the existing `send_email`; Mailtarget over SMTP is already in place (Settings card "Email (Mailtarget)", commit ba79b3a), so no new provider code.

## Design
**Database** (one migration):
- `candidate_login_codes(email pk lower, code_hash, expires_at, tries, sent_at)`: one live code per email.
- `candidate_passwords(email pk lower, password_hash, updated_at)`.
- `candidate_sessions(token_hash pk, email, expires_at)`; 30 days.
- `email_messages.via text not null default 'email' check (via in ('email','web'))`.
- RLS on, no policies on the two new tables (API only, via service connection).

**Passcode**: 6 random digits (`secrets`), only its sha256 kept, valid 10 minutes, 5 wrong tries kill it, a new one at most every 60 s per email (so the endpoint can't flood an inbox). Password: `hashlib.scrypt` (stdlib), random salt, `hmac.compare_digest`, min 8 chars; 5 wrong passwords in 15 min per email lock password login for 15 min (passcode still works). Session tokens: random, only the sha256 kept (same as `confirm_token`).

**API** (`api/app/karir_chat.py`, routes in `main.py`):
- `POST /karir/auth/code` {email} → validates the address, emails the code. Same answer whether or not the email has applied.
- `POST /karir/auth/login` {email, code} or {email, password} → `{token}`; same "wrong email or code/password" error either way. `POST /karir/auth/logout`.
- `POST /karir/auth/password` {password} (logged in) → sets or replaces the password.
- `GET /karir/chat?after=<id>` → messages for the session's email (email + web, oldest first).
- `POST /karir/chat` text → logs inbound (`via='web'`), runs `converse` in the background, returns at once.
- `POST /karir/chat/cv` file → `keep_chat_cv("email", email, …)` then `converse` with the problem code, like WhatsApp.
- Auth by `Authorization: Bearer <candidate token>`.

**Channel**: `web_channel(email)`: name "chat web", key = email; `say` only logs an outbound `via='web'` row (no mail); everything else reuses the email channel's db helpers, so `channel_code` stays "email" and CV bank, HR takeover and history work unchanged.

**Web**: `web/app/karir/chat-widget.tsx` (client), mounted in the /karir layout. Token in localStorage. Panel: email form with "Kirim kode" or a password field (toggle), then code form; "Atur kata sandi" link once logged in; then message list (bubbles left/right, WA green), text box, paperclip for CV (PDF/JPG/PNG ≤ 10 MB). Polls every 3 s while open.

## Left to the builder
Copy wording (Indonesian, like the rest of /karir), exact styling, polling details.
