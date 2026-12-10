"""The one door to WhatsApp. Nothing else calls the provider, so OpenWA can be swapped for the
WhatsApp Business Platform (pilot) here alone. Messages in both directions are kept in whatsapp_messages."""
import asyncio
import hashlib
import hmac
import logging
import random
import re
import time
from functools import cache
from urllib.parse import quote
from weakref import WeakKeyDictionary

import httpx

from app import db
from app import phone as phone_mod
from app.config import settings

log = logging.getLogger(__name__)


class WhatsAppError(Exception):
    pass


def configured() -> bool:
    return bool(settings.openwa_url and settings.openwa_api_key and settings.openwa_session)


@cache
def _parse_numbers(raw: str) -> frozenset[str]:
    numbers = set()
    for part in re.split(r"[,;\n]", raw):  # not on spaces: "+62 812 3456 7890" is one number
        if not part.strip():
            continue
        e164 = phone_mod.normalize(part)
        if e164:
            numbers.add(e164)
        else:
            log.warning("WHATSAPP_ALLOWED_NUMBERS: %r is not a phone number this app reads; skipped", part.strip())
    return frozenset(numbers)


def allowed_numbers() -> frozenset[str]:
    """WHATSAPP_ALLOWED_NUMBERS as E.164 numbers."""
    return _parse_numbers(settings.whatsapp_allowed_numbers)


def accepts_inbound() -> bool:
    """False when no sender may reach the webhook: WHATSAPP_ALLOW_ALL_NUMBERS is off (default) and the list is empty."""
    return settings.whatsapp_allow_all_numbers or bool(allowed_numbers())


def accepts_from(phone_e164: str) -> bool:
    return settings.whatsapp_allow_all_numbers or phone_e164 in allowed_numbers()


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_http: httpx.AsyncBaseTransport | None = None  # tests swap in an httpx.MockTransport


async def _request(method: str, path: str, **kw) -> dict:
    """One call to OpenWA's REST API (v0.29+): base OPENWA_URL (…/api), auth X-API-Key. Every failure is a
    WhatsAppError, so callers fall back to email. A 404 is NotFound."""
    try:
        async with httpx.AsyncClient(base_url=settings.openwa_url.rstrip("/"), transport=_http, timeout=30,
                                     headers={"X-API-Key": settings.openwa_api_key}) as c:
            r = await c.request(method, path, **kw)
    except httpx.HTTPError as e:
        raise WhatsAppError(f"OpenWA tidak bisa dihubungi ({type(e).__name__})") from e
    if r.status_code == 404:
        raise NotFound(f"OpenWA: tidak ditemukan ({path})")
    if r.status_code >= 400:
        raise WhatsAppError(f"OpenWA menolak ({r.status_code})")
    try:
        body = r.json()
    except ValueError:
        body = {}
    return body if isinstance(body, dict) else {}


class NotFound(WhatsAppError):
    pass


def session_id() -> str:
    """OPENWA_SESSION is the session's id (OpenWA's routes take the id, and a session-scoped key can't list sessions)."""
    sid = settings.openwa_session.strip().lower()
    if not _UUID.fullmatch(sid):
        raise WhatsAppError("OPENWA_SESSION harus id sesi OpenWA, bukan namanya")
    return sid


async def _transport(phone_e164: str, text: str) -> None:
    await _request("POST", f"/sessions/{session_id()}/messages/send-text",
                   json={"chatId": phone_e164.lstrip("+") + "@c.us", "text": text})


def signed(raw: bytes, header: str) -> bool:
    """OpenWA signs each webhook with the webhook's secret: X-OpenWA-Signature: sha256=<hex HMAC-SHA256 of the body>."""
    secret = settings.whatsapp_webhook_secret
    expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(header.encode("latin-1", "replace"), expected.encode())


async def phone_of(sender: str) -> str | None:
    """E.164 of a sender id: 628…@c.us directly; a privacy id (…@lid) through OpenWA's contact lookup.
    None when OpenWA doesn't know the contact; other failures raise, so the webhook fails and OpenWA retries."""
    if not sender.endswith("@lid"):
        return phone_mod.normalize(sender)
    try:
        found = await _request("GET", f"/sessions/{session_id()}/contacts/{quote(sender, safe='')}/phone")
    except NotFound:
        log.warning("OpenWA does not know the contact behind a @lid sender; message ignored")
        return None
    return phone_mod.normalize(str(found.get("phone") or ""))


async def download_media(chat_id: str, message_id: str, max_bytes: int) -> bytes | None:
    """The file of a received message (OpenWA keeps it for the media route). None when it is larger than max_bytes or
    OpenWA has none stored; other failures raise WhatsAppError."""
    path = f"/sessions/{session_id()}/messages/{quote(chat_id, safe='@.')}/{quote(message_id, safe='@._')}/media"
    try:
        async with httpx.AsyncClient(base_url=settings.openwa_url.rstrip("/"), transport=_http, timeout=60,
                                     headers={"X-API-Key": settings.openwa_api_key}) as c, c.stream("GET", path) as r:
            if r.status_code == 404:
                return None
            if r.status_code >= 400:
                raise WhatsAppError(f"OpenWA menolak ({r.status_code})")
            data = bytearray()
            async for chunk in r.aiter_bytes():
                data += chunk
                if len(data) > max_bytes:
                    return None
            return bytes(data)
    except httpx.HTTPError as e:
        raise WhatsAppError(f"OpenWA tidak bisa dihubungi ({type(e).__name__})") from e


async def session_status() -> dict:
    """OpenWA's view of the session ("status": connected, disconnected, ...); raises WhatsAppError when unreachable."""
    return await _request("GET", f"/sessions/{session_id()}")


_JITTER_MAX_MS = 2000
_send_locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = WeakKeyDictionary()
_last_send_at: float | None = None
_clock = time.monotonic
_sleep = asyncio.sleep


def _jitter_ms() -> float:
    return random.uniform(0, _JITTER_MAX_MS)


def _send_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _send_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _send_locks[loop] = lock
    return lock


async def send_text(phone_e164: str, text: str, application_id: str | None = None, stop_ack: bool = False,
                    sent_by: str | None = None) -> None:
    """Raises WhatsAppError when WhatsApp is off, the candidate said STOP, or the provider refused.
    stop_ack: the one reply that confirms a STOP may still go out."""
    global _last_send_at
    if not configured():
        raise WhatsAppError("WhatsApp belum dikonfigurasi")
    if not stop_ack and await db.opted_out(phone_e164):
        raise WhatsAppError("Kandidat sudah membalas STOP")
    async with _send_lock():
        delay_ms = settings.whatsapp_delay_between_messages_ms
        if delay_ms > 0 and _last_send_at is not None:
            target_s = (delay_ms + _jitter_ms()) / 1000.0
            remaining = target_s - (_clock() - _last_send_at)
            if remaining > 0:
                await _sleep(remaining)
        # the gap counts from each send's start, so OpenWA's typing pause (up to 5 s) overlaps the next wait
        _last_send_at = _clock()
    await _transport(phone_e164, text)
    await db.log_whatsapp("out", phone_e164, text, application_id, sent_by=sent_by)
