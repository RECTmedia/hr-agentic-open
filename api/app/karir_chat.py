"""The chat on /karir (11 Dec 2026, workshop demo). A candidate logs in with a 6-digit code sent to their email, or with
a password they set after a code login, then talks to the same candidate agent as on WhatsApp and email. Accounts
live here, never in Supabase Auth: RLS lets any "authenticated" user read every candidate."""
import asyncio
import hashlib
import hmac
import re
import secrets
import time
from datetime import timedelta
from functools import partial
from uuid import uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app import candidate_chat, db, email
from app.config import settings
from app.cvfile import MAX_CV_BYTES

router = APIRouter(prefix="/karir")

CODE_MINUTES = 10
CODE_TRIES = 5
CODE_GAP = timedelta(seconds=60)
PASSWORD_FAILS = 5
LOCK = timedelta(minutes=15)
SESSION_DAYS = 30
# also the answer while locked: a 429 would tell a stranger that this email has an account
WRONG = ("Email, kode, atau kata sandi salah. Setelah 5 kali salah, kata sandi dikunci 15 menit: "
         "masuk dengan kode email saja.")
EXPIRED = "Silakan masuk lagi."
CODES_PER_MINUTE = 20  # across all addresses: the form can't turn our sender into a spam source
_recent_codes: list[float] = []  # shortcut: per-process window; with several API workers each counts alone
MESSAGES_PER_MINUTE = 20  # per candidate: each message is an AI call, and a token makes a script cheap
_recent_messages: dict[str, list[float]] = {}  # shortcut: per-process, like _recent_codes


def _address(value: str) -> str:
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise ValueError("Alamat email tidak valid.")


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        found = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    except ValueError:
        return False
    return hmac.compare_digest(found.hex(), digest)


_DUMMY = hash_password("not-a-password")  # unknown emails pay the same scrypt cost: timing doesn't tell who exists


class EmailIn(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def _valid(cls, v: str) -> str:
        return _address(v)


class LoginIn(EmailIn):
    code: str | None = Field(None, max_length=10)
    password: str | None = Field(None, max_length=200)


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=200)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def candidate_email(authorization: str | None = Header(None)) -> str:
    """The logged-in candidate's email: every chat route takes it from the session, never from the request."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, EXPIRED)
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "select email from candidate_sessions where token_hash = %s and expires_at > now()", (_sha(token),))).fetchone()
    if row is None:
        raise HTTPException(401, EXPIRED)
    return row["email"]


async def purge_expired() -> None:
    """Hourly: expired sessions and codes are only clutter (they no longer log anyone in)."""
    async with db.pool.connection() as conn:
        await conn.execute("delete from candidate_sessions where expires_at < now()")
        await conn.execute("delete from candidate_login_codes where expires_at < now()")


@router.post("/auth/code")
async def send_code(body: EmailIn):
    if not (settings.smtp_host or settings.resend_api_key):
        raise HTTPException(503, "Pengiriman email belum diatur, jadi kode masuk tidak bisa dikirim. Hubungi tim HR.")
    now = time.monotonic()
    _recent_codes[:] = [t for t in _recent_codes if t > now - 60]
    if len(_recent_codes) >= CODES_PER_MINUTE:
        raise HTTPException(429, "Sedang banyak permintaan kode. Coba lagi dalam satu menit.")
    code = f"{secrets.randbelow(10**6):06d}"
    async with db.pool.connection() as conn:
        # one statement: two requests at once can't both pass the 60-second gap
        row = await (await conn.execute(
            "insert into candidate_login_codes (email, code_hash, expires_at) values (%s, %s, now() + %s) "
            "on conflict (email) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at, "
            "tries = 0, sent_at = now() where candidate_login_codes.sent_at < now() - %s returning email",
            (body.email, _sha(code), timedelta(minutes=CODE_MINUTES), CODE_GAP))).fetchone()
    if row is None:  # not counted against the cap: a refused request sends no mail
        raise HTTPException(429, "Kode baru saja dikirim. Tunggu satu menit sebelum minta kode lagi.")
    _recent_codes.append(now)
    company = settings.company_name.strip()
    try:
        await email.send_email(
            [body.email], f"Kode masuk {company or 'lowongan kerja'}: {code}",
            f"Kode masuk Anda: {code}\n\nKode ini berlaku {CODE_MINUTES} menit. Abaikan email ini kalau Anda tidak "
            f"memintanya.\n\nSalam,\nTim Rekrutmen {company}".rstrip(), reply_to=False)
    except email.EmailError:
        if now in _recent_codes:
            _recent_codes.remove(now)
        async with db.pool.connection() as conn:  # not sent: let them ask again at once
            await conn.execute("delete from candidate_login_codes where email = %s", (body.email,))
        raise HTTPException(503, "Kode masuk gagal dikirim. Coba lagi sebentar lagi.")
    return {"status": "sent"}


async def _new_session(address: str) -> dict:
    token = secrets.token_urlsafe(32)
    async with db.pool.connection() as conn:
        await conn.execute("insert into candidate_sessions (token_hash, email, expires_at) values (%s, %s, now() + %s)",
                           (_sha(token), address, timedelta(days=SESSION_DAYS)))
    return {"token": token, "email": address}


async def _code_ok(address: str, code: str) -> bool:
    async with db.pool.connection() as conn, conn.transaction():
        row = await (await conn.execute(
            "select code_hash, tries from candidate_login_codes where email = %s and expires_at > now() for update",
            (address,))).fetchone()
        if row is None or row["tries"] >= CODE_TRIES:
            return False
        if hmac.compare_digest(row["code_hash"], _sha(code.strip())):
            await conn.execute("delete from candidate_login_codes where email = %s", (address,))  # a code works once
            return True
        await conn.execute("update candidate_login_codes set tries = tries + 1 where email = %s", (address,))
        return False


async def _password_ok(address: str, password: str) -> bool:
    """One statement takes an attempt before the password is checked: the row lock queues parallel guesses, so at
    most PASSWORD_FAILS are checked per LOCK. Locked and unknown emails pay the same scrypt and get the same answer."""
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "update candidate_passwords set "
            "fails = case when locked_until <= now() or failed_at < now() - %(lock)s then 1 else fails + 1 end, "
            "locked_until = case when locked_until <= now() then null "
            "when failed_at >= now() - %(lock)s and fails + 1 >= %(max)s then now() + %(lock)s else locked_until end, "
            "failed_at = now() "  # cleared again on success
            "where email = %(email)s and (locked_until is null or locked_until <= now()) returning password_hash",
            {"max": PASSWORD_FAILS, "lock": LOCK, "email": address})).fetchone()
    # scrypt takes tens of ms: off the event loop, or one guesser stalls every request
    ok = await asyncio.to_thread(check_password, password, row["password_hash"] if row else _DUMMY) and row is not None
    if ok:
        async with db.pool.connection() as conn:
            await conn.execute("update candidate_passwords set fails = 0, locked_until = null, failed_at = null where email = %s", (address,))
    return ok


@router.post("/auth/login")
async def login(body: LoginIn):
    if body.code:
        ok = await _code_ok(body.email, body.code)
    elif body.password:
        ok = await _password_ok(body.email, body.password)
    else:
        raise HTTPException(422, "Isi kode atau kata sandi.")
    if not ok:
        raise HTTPException(401, WRONG)
    return await _new_session(body.email)


@router.post("/auth/password")
async def set_password(body: PasswordIn, authorization: str | None = Header(None), address: str = Depends(candidate_email)):
    """Sets or replaces the password; every other session of this email ends (a lost phone stays logged in otherwise)."""
    async with db.pool.connection() as conn:
        await conn.execute("delete from candidate_sessions where email = %s and token_hash <> %s",
                           (address, _sha((authorization or "").partition(" ")[2])))
        await conn.execute(
            "insert into candidate_passwords (email, password_hash) values (%s, %s) on conflict (email) do update set "
            "password_hash = excluded.password_hash, fails = 0, locked_until = null, updated_at = now()",
            (address, await asyncio.to_thread(hash_password, body.password)))
    return {"status": "ok"}


@router.post("/auth/logout")
async def logout(authorization: str | None = Header(None), _: str = Depends(candidate_email)):
    token = (authorization or "").partition(" ")[2]
    async with db.pool.connection() as conn:
        await conn.execute("delete from candidate_sessions where token_hash = %s", (_sha(token),))
    return {"status": "ok"}


@router.get("/chat")
async def messages(after: int = Query(0, ge=0, le=2**63 - 1), address: str = Depends(candidate_email)):
    return {"email": address, "messages": await db.karir_messages(address, after)}


def _take_message_slot(address: str) -> None:
    now = time.monotonic()
    recent = [t for t in _recent_messages.get(address, []) if t > now - 60]
    if len(recent) >= MESSAGES_PER_MINUTE:
        raise HTTPException(429, "Pesan terlalu cepat. Tunggu sebentar lalu kirim lagi.")
    _recent_messages[address] = [*recent, now]


@router.post("/chat", status_code=202)
async def post_message(body: MessageIn, background: BackgroundTasks, address: str = Depends(candidate_email)):
    from app.main import _answer_later  # main imports this module

    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Pesan kosong.")
    _take_message_slot(address)
    message_id = f"web:{uuid4().hex}"
    await db.log_email("in", address, text, external_id=message_id, via="web")
    background.add_task(_answer_later, "Web", address,
                        partial(candidate_chat.converse, candidate_chat.web_channel(address), text, message_id))
    return {"status": "ok"}


@router.post("/chat/cv", status_code=202)
async def post_cv(request: Request, background: BackgroundTasks, address: str = Depends(candidate_email)):
    from app.main import _answer_later, keep_chat_cv

    try:
        size = int(request.headers.get("content-length", ""))
    except ValueError:
        raise HTTPException(411, "Ukuran file tidak diketahui.")
    if size > MAX_CV_BYTES + 64 * 1024:
        raise HTTPException(413, "File lebih dari 10 MB. Kirim PDF yang lebih kecil atau foto CV.")
    _take_message_slot(address)
    async with request.form(max_files=1, max_fields=2) as form:
        file = form.get("file")
        if file is None or isinstance(file, str):
            raise HTTPException(422, "Pilih file CV.")
        data = await file.read(MAX_CV_BYTES + 1)
        filename = re.sub(r"[\r\n]", " ", file.filename or "cv")[:120]
    text = f"[CV] {filename}"
    message_id = f"web:{uuid4().hex}"
    await db.log_email("in", address, text, external_id=message_id, via="web")

    async def answer() -> None:
        problem = None
        if not await db.email_opted_out(address):  # after STOP no CV is kept
            problem = await keep_chat_cv("email", address, data if len(data) <= MAX_CV_BYTES else None, filename, message_id)
        await candidate_chat.converse(candidate_chat.web_channel(address), text, message_id, problem)
    background.add_task(_answer_later, "Web", address, answer)
    return {"status": "ok"}
