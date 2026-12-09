"""Company name and logo HR sets in Pengaturan. The name falls back to COMPANY_NAME in .env and is
what candidates see in emails, WhatsApp and /karir; the logo shows on /karir."""
import base64
import hashlib

from app import db
from app.config import settings

KEY = "company"
MAX_LOGO_BYTES = 300 * 1024
# Sniffed from the bytes, never trusted from the upload's own label. No SVG: it can carry script.
_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))
_ENV_NAME = settings.company_name


class LogoError(ValueError):
    pass


def sniff(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((t for magic, t in _MAGIC if data.startswith(magic)), None)


def parse_logo(data_url: str) -> tuple[bytes, str]:
    """A data URL from the browser's file reader -> (bytes, sniffed type)."""
    head, _, b64 = data_url.partition(",")
    if not head.startswith("data:") or ";base64" not in head:
        raise LogoError("Logo harus berupa file gambar.")
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError as e:
        raise LogoError("File logo tidak bisa dibaca.") from e
    if len(data) > MAX_LOGO_BYTES:
        raise LogoError("Logo terlalu besar. Maksimal 300 KB.")
    kind = sniff(data)
    if not kind:
        raise LogoError("Logo harus PNG, JPG, atau WebP.")
    return data, kind


def apply(saved: dict | None) -> None:
    settings.company_name = ((saved or {}).get("name") or "").strip() or _ENV_NAME


async def load() -> None:
    apply(await db.get_setting(KEY))


async def logo() -> tuple[bytes, str, str] | None:
    """(bytes, type, short hash for cache-busting) or None."""
    saved = await db.get_setting(KEY) or {}
    if not saved.get("logo"):
        return None
    data = base64.b64decode(saved["logo"])
    return data, saved["logo_type"], hashlib.sha256(data).hexdigest()[:10]
