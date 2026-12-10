import asyncio
import base64
import logging
import smtplib
from email.message import EmailMessage

import resend
from email_validator import EmailNotValidError, validate_email

from app.config import settings

log = logging.getLogger(__name__)

SUBJECT = "Lamaran Anda untuk posisi {job_title}"
BODY = (
    "Terima kasih atas minat Anda pada posisi {job_title}. Setelah meninjau lamaran Anda, kami memutuskan untuk "
    "tidak melanjutkan ke tahap berikutnya. Kami menghargai waktu yang telah Anda luangkan dan semoga sukses dalam "
    "perjalanan karier Anda.\n\nSalam,\nTim HR"
)

INVITE_SUBJECT = "Undangan wawancara: {job_title}"
INVITE_BODY = (
    "{greeting}\n\nTerima kasih atas lamaran Anda untuk posisi {job_title}. Kami ingin mengundang Anda ke satu "
    "sesi wawancara bersama tim HR.\n\nPilih salah satu jadwal berikut:\n{slots}\n\n{how}\nSalam,\nTim Rekrutmen{company}"
)
CONFIRM_SUBJECT = "Konfirmasi lamaran: {job_title}"
CONFIRM_BODY = (
    "{greeting}\n\n"
    "Terima kasih sudah melamar posisi {job_title}{where}. Untuk melanjutkan proses lamaran, mohon konfirmasi apakah "
    "Anda masih berminat, berapa ekspektasi gaji Anda, di mana Anda tinggal, dan kapan bisa mulai bekerja.\n\n"
    "Buka form konfirmasi: {link}\n\n"
    "Mengisinya sekitar 2 menit. Tautan ini berlaku {days} hari.{reply}\n\n"
    "Salam,\nTim Rekrutmen{company}"
)
CONFIRM_REMINDER_SUBJECT = "Pengingat: konfirmasi lamaran {job_title}"
CONFIRM_REMINDER_BODY = (
    "{greeting}\n\n"
    "Kami belum menerima konfirmasi Anda untuk posisi {job_title}{where}. Kalau masih berminat, mohon isi form ini "
    "(sekitar 2 menit): {link}{reply}\n\n"
    "Tautan di email sebelumnya sudah tidak berlaku; pakai tautan di email ini.\n\n"
    "Salam,\nTim Rekrutmen{company}"
)
REMINDER_SUBJECT = "Pengingat: jadwal wawancara {job_title}"
REMINDER_BODY = (
    "{greeting}\n\nKami belum menerima pilihan jadwal wawancara Anda untuk posisi {job_title}. Jika Anda masih berminat, "
    "pilih salah satu jadwal berikut:\n{slots}\n\n{how}\nSalam,\nTim Rekrutmen{company}"
)


def is_valid_address(address: str | None) -> bool:
    """The one test for a usable email, for HR-entered and AI-extracted addresses alike."""
    if not address:
        return False
    try:
        validate_email(address, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


class EmailError(Exception):
    """The email service refused or could not be reached; the message is its reason."""


async def send_email(to: list[str], subject: str, body: str, attachments: list[dict] | None = None,
                     reply_to: bool = True, headers: dict | None = None) -> None:
    """reply_to: candidate mail carries EMAIL_REPLY_TO so their answer reaches the candidate agent; staff mail doesn't."""
    if settings.email_redirect_to:
        subject = f"[TEST to {', '.join(to)}] {subject}"
        to = [settings.email_redirect_to]
    if settings.smtp_host:
        try:
            await asyncio.to_thread(_smtp, to, subject, body, attachments, reply_to, headers)
        except (OSError, smtplib.SMTPException) as e:
            # callers log only "EmailError": the reason (a refused login, a timeout) is logged here, without addresses
            log.warning("SMTP send via %s:%s failed: %s %s", settings.smtp_host, settings.smtp_port, type(e).__name__,
                        getattr(e, "smtp_code", ""))
            raise EmailError(f"Server email (SMTP) menolak atau tidak bisa dihubungi: {type(e).__name__}") from e
        return
    if not settings.resend_api_key:
        return _no_sender()
    resend.api_key = settings.resend_api_key
    params = {"from": settings.email_from, "to": to, "subject": subject, "text": body}
    if reply_to and settings.email_reply_to:
        params["reply_to"] = settings.email_reply_to
    if headers:
        params["headers"] = headers
    if attachments:
        params["attachments"] = [{"filename": a["filename"], "content": base64.b64encode(a["content"]).decode()} for a in attachments]
    try:
        await asyncio.to_thread(resend.Emails.send, params)
    except Exception as e:  # Resend refusals and network errors alike
        raise EmailError((getattr(e, "message", None) or str(e) or type(e).__name__)[:300]) from e


def _no_sender() -> None:
    """W6 / P1 #2: no sender is a failure HR sees, never a silent "sent". Nothing of the message is logged: it can
    hold a candidate's address and a confirmation link. (Tests replace this with a no-op.)"""
    log.warning("Email not sent: neither SMTP_HOST nor RESEND_API_KEY is set")
    raise EmailError("Pengirim email belum diatur (SMTP atau Resend), jadi email tidak terkirim.")


def _smtp(to: list[str], subject: str, body: str, attachments: list[dict] | None, reply_to: bool, headers: dict | None) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.email_from, ", ".join(to), subject
    if reply_to and settings.email_reply_to:
        msg["Reply-To"] = settings.email_reply_to
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(body)
    for a in attachments or []:
        msg.add_attachment(a["content"], maintype="application", subtype="pdf", filename=a["filename"])
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
        if settings.smtp_starttls:
            s.starttls()
        if settings.smtp_user:
            s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)


async def send_rejection_email(to: str, job_title: str) -> None:
    await send_email([to], SUBJECT.format(job_title=job_title), BODY.format(job_title=job_title))


def _greeting(name: str | None) -> str:
    return f"Halo {name.strip()}," if name and name.strip() else "Halo,"


def slot_lines(slots: list[dict]) -> str:
    """Numbered for a reply by number: "1) Sen 8 Des, 10.00 WIB"."""
    from app.calcom import format_when
    return "\n".join(f"{i}) {format_when(s['start_at'])} WIB" for i, s in enumerate(slots, 1))


def _how_to_pick(link: str | None) -> str:
    """A reply only reaches the candidate agent when EMAIL_REPLY_TO is set; without it, don't ask for one."""
    lines = (['Balas email ini dengan nomor jadwal yang Anda pilih, misalnya "2". Tidak perlu membuka tautan apa pun.']
             if settings.email_reply_to else [])
    if link:
        lines.append(f"{'Atau p' if lines else 'P'}ilih jadwal lain melalui tautan ini: {link}")
    return "\n".join(lines) + ("\n" if lines else "")


def _reply_line() -> str:
    """Only when replies reach the candidate agent (EMAIL_REPLY_TO set)."""
    return ("\n\nAnda juga bisa langsung membalas email ini dengan jawaban Anda (minat, ekspektasi gaji, domisili, "
            "kapan bisa mulai), tanpa mengisi form." if settings.email_reply_to else "")


def _signature() -> str:
    company = settings.company_name.strip()
    return f" {company}" if company else ""


async def send_interview_invite(to: str, name: str | None, job_title: str, slots: list[dict], link: str | None = None) -> None:
    body = INVITE_BODY.format(greeting=_greeting(name), job_title=job_title, slots=slot_lines(slots),
                              how=_how_to_pick(link), company=_signature())
    await send_email([to], INVITE_SUBJECT.format(job_title=job_title), body)


async def send_interview_reminder(to: str, name: str | None, job_title: str, slots: list[dict], link: str | None = None) -> None:
    body = REMINDER_BODY.format(greeting=_greeting(name), job_title=job_title, slots=slot_lines(slots),
                                how=_how_to_pick(link), company=_signature())
    await send_email([to], REMINDER_SUBJECT.format(job_title=job_title), body)


def _where(company: str, location: str | None) -> str:
    return (f" di {company}" if company else "") + (f", {location}" if location else "")


async def send_confirmation_request(to: str, name: str | None, job_title: str, location: str | None, link: str, days: int) -> None:
    from app.config import settings

    company = settings.company_name.strip()
    body = CONFIRM_BODY.format(
        greeting=_greeting(name), job_title=job_title, where=_where(company, location), link=link, days=days,
        company=f" {company}" if company else "", reply=_reply_line(),
    )
    await send_email([to], CONFIRM_SUBJECT.format(job_title=job_title), body)


async def send_confirmation_reminder(to: str, name: str | None, job_title: str, location: str | None, link: str) -> None:
    from app.config import settings

    company = settings.company_name.strip()
    body = CONFIRM_REMINDER_BODY.format(
        greeting=_greeting(name), job_title=job_title, where=_where(company, location), link=link,
        company=f" {company}" if company else "", reply=_reply_line(),
    )
    await send_email([to], CONFIRM_REMINDER_SUBJECT.format(job_title=job_title), body)


async def send_staff_email(subject: str, body: str) -> None:
    from app import db  # db imports this module, so import it late

    to = await db.staff_emails()
    if not to:
        log.warning("No staff to email. Subject: %s", subject)
        return
    try:  # a heads-up for staff; a failure must not stop the candidate's next step
        await send_email(to, subject, body, reply_to=False)
    except EmailError as e:
        log.error("Staff email failed: %s. Subject: %s", e, subject)


async def send_reply(to: str, subject: str | None, body: str, in_reply_to: str | None) -> None:
    """The candidate agent's answer to an email, threaded under the candidate's message."""
    subject = (subject or "Lamaran Anda").strip()
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    # Auto-Submitted (RFC 3834): well-behaved autoresponders don't answer it, so two bots can't loop
    thread = {"Auto-Submitted": "auto-replied", **({"In-Reply-To": in_reply_to, "References": in_reply_to} if in_reply_to else {})}
    await send_email([to], subject[:200], body, headers=thread)
