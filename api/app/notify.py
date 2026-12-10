"""Reaching a candidate by email, WhatsApp or both. Email goes out when there is an address; WhatsApp when
the candidate has a number, WhatsApp is on and they never said STOP. A candidate who logged in to the /karir chat
also finds the WhatsApp text there. One channel that worked is enough."""
import logging
from collections.abc import Awaitable, Callable

from app import db, email, whatsapp

log = logging.getLogger(__name__)


def can_whatsapp(app: dict) -> bool:
    return bool(app.get("phone_e164")) and whatsapp.configured() and not app.get("opted_out_at")


def reachable(app: dict) -> bool:
    """After STOP nobody writes again, on any channel (applies across all jobs)."""
    return not app.get("opted_out_at") and (email.is_valid_address(app.get("email")) or can_whatsapp(app))


async def reach(app: dict, send_email: Callable[[], Awaitable[None]] | None, wa_text: str | None,
                sent_by: str | None = None) -> str | None:
    """Sends on every channel the candidate has; None when at least one went out, else why none did."""
    errors, sent = [], False
    if app.get("opted_out_at"):
        return "Kandidat meminta tidak dihubungi lagi (STOP)"
    if send_email and email.is_valid_address(app.get("email")):
        try:
            await send_email()
            sent = True
        except email.EmailError as e:
            errors.append(str(e))
    if wa_text and can_whatsapp(app):
        try:
            await whatsapp.send_text(app["phone_e164"], wa_text, str(app["id"]), sent_by=sent_by)
            sent = True
        except whatsapp.WhatsAppError as e:
            log.warning("WhatsApp to application %s failed: %s", app["id"], e)
            errors.append(f"WhatsApp: {e}")
    if wa_text and email.is_valid_address(app.get("email")) and await db.post_to_karir_chat(
            app["email"], wa_text, str(app["id"]), sent_by):  # after the email: its logged copy counts as posted
        sent = True
    if sent:
        return None
    return "; ".join(errors) or "Tidak ada email atau nomor WhatsApp yang bisa dipakai"


def _hi(name: str | None) -> str:
    return f"Halo Kak {name.split()[0]}" if name and name.strip() else "Halo Kak"


def confirm_text(name: str | None, company: str, job: str, location: str | None, link: str) -> str:
    who = f"Asisten Rekrutmen {company}" if company else "asisten rekrutmen"
    where = f" di {location}" if location else ""
    return (f"{_hi(name)}, saya {who}, asisten berbasis AI. Terima kasih sudah melamar posisi {job}{where}. "
            f"Mohon konfirmasi minat, ekspektasi gaji, domisili, dan kapan bisa mulai: balas pesan ini atau isi form {link} . "
            "Balas STOP kalau tidak ingin dihubungi lagi.")


def confirm_reminder_text(name: str | None, job: str, link: str) -> str:
    return f"{_hi(name)}, kami belum menerima konfirmasi Anda untuk posisi {job}. Masih berminat? Balas pesan ini atau isi form {link} ."


def _slots_wa(slots: list[dict], link: str | None) -> str:
    text = "\n" + email.slot_lines(slots) + '\nBalas dengan nomor jadwal yang Anda pilih, misalnya "2".'
    return text + (f" Atau pilih jadwal lain di sini: {link}" if link else "")


def invite_text(name: str | None, job: str, slots: list[dict], link: str | None = None) -> str:
    return f"{_hi(name)}, Anda diundang wawancara untuk posisi {job}. Pilih salah satu jadwal berikut:{_slots_wa(slots, link)}"


def invite_reminder_text(name: str | None, job: str, slots: list[dict], link: str | None = None) -> str:
    return f"{_hi(name)}, Anda belum memilih jadwal wawancara untuk posisi {job}. Jadwal yang masih tersedia:{_slots_wa(slots, link)}"


def cv_request_text(name: str | None, job: str) -> str:
    return (f"{_hi(name)}, terima kasih sudah melamar posisi {job}. Berkas yang kami terima sepertinya bukan CV "
            "(misalnya tangkapan layar atau dokumen lain). Mohon kirim CV Anda dengan membalas pesan ini, dalam bentuk "
            "PDF atau foto, paling besar 10 MB. CV yang baru langsung kami nilai.")


def rejection_text(name: str | None, job: str) -> str:
    return (f"{_hi(name)}, terima kasih atas minat Anda pada posisi {job}. Setelah meninjau lamaran Anda, kami belum dapat "
            "melanjutkan ke tahap berikutnya. Semoga sukses untuk langkah Anda selanjutnya.")
