"""Channel status (6 Dec 2026): whether WhatsApp (the OpenWA session), email sending (Resend) and email receiving
work. Checked every hour by /cron/reminders and on HR's click; Beranda warns, and HR is emailed once when a channel
breaks. ok: True works, False broken, None unknown or not set up (a hint, not an alarm)."""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr

import resend

from app import db, email, whatsapp
from app.config import settings

KEY = "channel_status"
WA_UP = {"connected", "ready", "authenticated", "online", "working"}  # OpenWA's session.status when it can send
QUIET_DAYS = 7
NAMES = {"whatsapp": "WhatsApp", "email_send": "Pengiriman email", "email_receive": "Balasan email"}


async def _whatsapp() -> dict:
    if not whatsapp.configured():
        return {"ok": None, "detail": "WhatsApp belum diatur"}
    try:
        status = str((await whatsapp.session_status()).get("status") or "").lower()
    except whatsapp.WhatsAppError as e:
        return {"ok": False, "detail": f"{e}. Pesan WhatsApp tidak terkirim dan tidak diterima."}
    if status in WA_UP:
        return {"ok": True, "detail": "Terhubung"}
    return {"ok": False, "detail": f"Sesi WhatsApp {status or 'tidak diketahui'}: pindai ulang QR di OpenWA. "
                                   "Sampai itu, pesan WhatsApp tidak terkirim dan tidak diterima."}


async def _email_send() -> dict:
    if settings.resend_api_key:
        domain = parseaddr(settings.email_from)[1].rpartition("@")[2].lower()
        resend.api_key = settings.resend_api_key
        try:
            found = await asyncio.to_thread(resend.Domains.list)
        except Exception as e:  # an invalid key lands here too
            return {"ok": False, "detail": f"Resend tidak bisa dicek ({type(e).__name__}): periksa API key."}
        rows = found.get("data") if isinstance(found, dict) else found
        status = next((d.get("status") for d in rows or [] if str(d.get("name", "")).lower() == domain), None)
        if status == "verified":
            return {"ok": True, "detail": f"Domain {domain} terverifikasi"}
        return {"ok": False, "detail": f"Domain {domain} {'belum terverifikasi' if status else 'tidak ada'} di Resend: email tidak terkirim."}
    if settings.smtp_host:
        return {"ok": None, "detail": "Lewat SMTP: tidak bisa dicek otomatis"}
    return {"ok": False, "detail": "Pengirim email belum diatur: email tidak terkirim."}


async def _email_receive() -> dict:
    if not ((settings.resend_webhook_secret and settings.resend_api_key) or settings.email_webhook_secret):
        return {"ok": False, "detail": "Penerimaan balasan email belum diatur: balasan kandidat tidak masuk."}
    last = await db.last_inbound_email()
    if last is None or last < datetime.now(timezone.utc) - timedelta(days=QUIET_DAYS):
        return {"ok": None, "detail": f"Belum ada email masuk selama {QUIET_DAYS} hari. Bisa jadi wajar, atau penerimaannya terputus."}
    return {"ok": True, "detail": f"Email terakhir masuk {last.astimezone(timezone(timedelta(hours=7))):%d-%m-%Y %H.%M} WIB"}


async def check() -> dict:
    return {"whatsapp": await _whatsapp(), "email_send": await _email_send(), "email_receive": await _email_receive(),
            "checked_at": datetime.now(timezone.utc).isoformat()}


async def refresh() -> dict:
    """Checks, stores, and emails HR about each channel that just broke (once, until it works again). With email
    sending itself broken no email is tried: Beranda shows it."""
    old = await db.get_setting(KEY) or {}
    new = await check()
    await db.set_setting(KEY, new, None)
    broke = [k for k in NAMES if new[k]["ok"] is False and (old.get(k) or {}).get("ok") is not False]
    if broke and new["email_send"]["ok"] is not False:
        body = "\n\n".join(f"{NAMES[k]}: {new[k]['detail']}" for k in broke)
        await email.send_staff_email(f"Perlu tindakan: {', '.join(NAMES[k] for k in broke)} bermasalah",
                                     f"{body}\n\nStatus lengkap ada di Pengaturan → Saluran.")
    return new
