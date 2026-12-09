"""Candidates' email replies, from a Cloudflare Email Worker (cloudflare/email-worker.js, the raw message signed with
EMAIL_WEBHOOK_SECRET) or from Resend Inbound (fetched from Resend's API). Only the candidate's own new text reaches the
agent: quoted history, auto-replies and mail-list traffic are dropped."""
import asyncio
import base64
import html
import hashlib
import hmac
import logging
import re
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

import httpx
import resend

from app.config import settings
from app.cvfile import MAX_CV_BYTES, detect_cv_mime

log = logging.getLogger(__name__)

MAX_RAW = 12 * 1024 * 1024  # bytes of MIME: a CV of up to 10 MB with its encoding; bounded for anyone posting junk
MAX_WEBHOOK_BODY = 2 * MAX_RAW  # the Worker's JSON: the raw email in base64, plus a little
HEADERS_PEEK = 64 * 1024  # an email over MAX_RAW is read for its headers only, to tell a verified sender it is too big
_QUOTE_STARTS = re.compile(
    r"^(on .{3,200} wrote:|pada .{3,200} menulis:|-{2,}\s*original message\s*-{2,}|-{2,}\s*pesan asli\s*-{2,}|"
    r"(from|dari|sent|dikirim): .*@.*|_{5,}|-- ?|sent from my .+|dikirim dari .+)$", re.IGNORECASE)


def signed(raw_body: bytes, header: str) -> bool:
    secret = settings.email_webhook_secret
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(header.encode("latin-1", "replace"), expected.encode())


def new_text(body: str) -> str:
    """The reply above the quoted thread: stops at "On … wrote:", "Pada … menulis:", a forwarded header or '>' lines."""
    kept = []
    for line in body.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith(">") or _QUOTE_STARTS.match(line.rstrip("\n")) or _QUOTE_STARTS.match(stripped):
            break
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()[:4000]


def parse(raw_b64: str, too_big: bool = False) -> dict | None:
    """{"sender", "subject", "message_id", "text", "auto", "verified", "cv", "cv_problem"} from the forwarded MIME, or
    None when unreadable. too_big: the Worker sent only the start of an email over its limit."""
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except (ValueError, TypeError):
        return None
    return _too_big(raw[:HEADERS_PEEK]) if too_big else parse_mime(raw)


def parse_mime(raw: bytes) -> dict | None:
    if len(raw) > MAX_RAW:
        return _too_big(raw[:HEADERS_PEEK])
    try:
        return _read(BytesParser(policy=policy.default).parsebytes(raw))
    except Exception:  # malformed headers or parts: ignored, HR has the Worker's forwarded copy
        return None


def _too_big(head: bytes) -> dict | None:
    """An email over MAX_RAW: only its headers, so a verified sender can be told to send something smaller."""
    try:
        mail = _read(BytesParser(policy=policy.default).parsebytes(head, headersonly=True), body=False)
    except Exception:
        return None
    return {**mail, "text": "", "cv": None, "cv_problem": "too_big"}


def _cv(msg) -> tuple[dict | None, str | None]:
    """The first attachment that is a CV (PDF or image, at most MAX_CV_BYTES) as {"filename", "data"}; else why
    none was usable ("too_big", "not_a_cv"), or (None, None) when nothing was attached."""
    problem = None
    for part in msg.iter_attachments():
        try:
            data = part.get_content()
        except (LookupError, ValueError):
            continue
        if not isinstance(data, bytes):
            continue
        if len(data) > MAX_CV_BYTES:
            problem = "too_big"
        elif detect_cv_mime(data) is None:
            problem = problem or "not_a_cv"
        else:
            return {"filename": (part.get_filename() or "cv")[:200], "data": data}, None
    return None, problem


def _read(msg, body: bool = True) -> dict:
    sender = parseaddr(str(msg.get("From") or ""))[1].strip().lower()
    part = msg.get_body(preferencelist=("plain", "html")) if body else None
    try:
        content = part.get_content() if part is not None else ""
    except (LookupError, ValueError):
        content = ""
    if part is not None and part.get_content_type() == "text/html":
        content = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", content, flags=re.IGNORECASE | re.DOTALL)
        content = re.sub(r"<(br|/p|/div)[^>]*>", "\n", content, flags=re.IGNORECASE)
        content = html.unescape(re.sub(r"<[^>]+>", "", content))
    auto = (str(msg.get("Auto-Submitted") or "no").lower() != "no"
            or str(msg.get("Precedence") or "").lower() in ("bulk", "junk", "list")
            or bool(msg.get("List-Id")) or bool(msg.get("X-Autoreply")) or bool(msg.get("X-Autorespond")))
    # The receiving server prepends its verdict, so the first one is Cloudflare's; a sender can add more below it.
    verdicts = msg.get_all("ARC-Authentication-Results") or msg.get_all("Authentication-Results") or [""]
    results = str(verdicts[0]).lower()
    return {
        "sender": sender, "subject": str(msg.get("Subject") or "")[:200] or None,
        "message_id": str(msg.get("Message-ID") or "").strip()[:300] or None,
        "text": new_text(content if isinstance(content, str) else ""), "auto": auto,
        # Only a positive verdict lets the agent act: a missing, none or failed check could be anyone using the address
        "verified": bool(re.search(r"\b(dmarc|dkim)=pass\b", results)),
        **dict(zip(("cv", "cv_problem"), _cv(msg) if body and msg.is_multipart() else (None, None))),
    }


def ours(address: str) -> bool:
    """Our own sending and reply addresses: answering them would loop."""
    mine = {parseaddr(settings.email_from)[1].lower(), settings.email_reply_to.lower()}
    return address in {m for m in mine if m}


async def from_resend(email_id: str) -> dict | None:
    """An email Resend Inbound received, read like the Worker's. "verified" is Resend's own DKIM/DMARC result: its
    receiving server sets it, where a sender can't write it, unlike a header. Errors reaching Resend raise, so Resend
    retries the webhook."""
    resend.api_key = settings.resend_api_key
    received = await asyncio.to_thread(resend.Emails.Receiving.get, email_id)
    url = (received.get("raw") or {}).get("download_url")
    if settings.email_forward_to and url and not ours(parseaddr(str(received.get("from") or ""))[1].lower()):
        await _forward(email_id, received, url)  # first, as the Worker did, so HR sees even what the agent skips
    mail = parse_mime(raw) if url and (raw := await _download(url)) else None
    if mail:
        auth = received.get("authentication") or {}
        mail["verified"] = "pass" in (auth.get("dkim"), auth.get("dmarc"))
    return mail


async def _download(url: str) -> bytes | None:
    """The raw email from Resend's signed link; past MAX_RAW only its start (HR has the forwarded copy)."""
    async with httpx.AsyncClient(timeout=30) as client, client.stream("GET", url) as r:
        r.raise_for_status()
        raw = bytearray()
        async for chunk in r.aiter_bytes():
            raw += chunk
            if len(raw) > MAX_RAW:
                return bytes(raw)  # parse_mime reads just its headers, to tell the sender it is too big
        return bytes(raw)


async def _forward(email_id: str, received: dict, url: str) -> None:
    """HR's copy, the original attached as .eml (with any attachment, e.g. a CV). The idempotency key stops Resend's
    retries of this webhook from sending it twice."""
    params = {"from": settings.email_from, "to": [settings.email_forward_to],
              "subject": f"Balasan dari {received.get('from')}: {received.get('subject') or '(tanpa subjek)'}"[:200],
              "text": (received.get("text") or "Isi email ada di lampiran.")[:20_000],
              "attachments": [{"filename": "email-asli.eml", "path": url, "content_type": "message/rfc822"}]}
    try:
        await asyncio.to_thread(resend.Emails.send, params, {"idempotency_key": f"forward/{email_id}"})
    except Exception as e:  # HR's copy never costs the candidate their answer; the email also stays in Resend
        # A retry refetches a fresh signed link, so Resend refuses the reused key: HR already has this copy
        if "idempotent" in str(getattr(e, "error_type", "")):
            return
        log.warning("forwarding a reply to HR failed: %s", (getattr(e, "message", None) or str(e) or type(e).__name__)[:300])
