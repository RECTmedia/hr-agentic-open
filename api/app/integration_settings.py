"""HR's integration settings override the environment for this API process."""
import asyncio
import re
from typing import Literal
from uuid import UUID

import httpx
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException

from app import db, phone as phone_mod
from app.auth import User, require_hr
from app.config import settings

FIELDS = {
    # "resend" is the stored key's old name: it now holds the Mailtarget SMTP password and the sender. Resend keys and
    # the test redirect come from the environment only (10 Dec 2026); values saved here earlier are no longer applied.
    "resend": ("email_from", "smtp_password"),
    "calcom": ("calcom_webhook_secret",),
    "openwa": (
        "openwa_url", "openwa_api_key", "openwa_session", "whatsapp_webhook_secret",
        "whatsapp_allowed_numbers",
    ),
}
RETIRED = {"resend_api_key", "resend_webhook_secret", "email_redirect_to"}  # saved before 10 Dec 2026, now ignored
SECRET_FIELDS = {"smtp_password", "calcom_webhook_secret", "openwa_api_key", "whatsapp_webhook_secret"}
_ENV = {field: getattr(settings, field) for fields in FIELDS.values() for field in fields}
LOCKS = {provider: asyncio.Lock() for provider in FIELDS}

router = APIRouter(prefix="/settings/integrations")
Provider = Literal["resend", "openwa"]


def _url(value: str) -> httpx.URL | None:
    try:
        return httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        return None


def _origin(value: str) -> tuple[str, str, int | None] | None:
    url = _url(value)
    if url is None or url.scheme not in ("http", "https") or not url.host:
        return None
    return url.scheme, url.host, url.port


def _effective(provider: str, saved: dict) -> dict[str, str]:
    values = {field: saved.get(field, _ENV[field]) for field in FIELDS[provider]}
    if provider == "openwa":
        key_origin = (tuple(saved.get("openwa_key_origin") or ()) if "openwa_api_key" in saved
                      else _origin(_ENV["openwa_url"]))
        if _origin(values["openwa_url"]) != key_origin:
            values["openwa_api_key"] = ""
    return values


def apply(provider: str, saved: dict) -> None:
    for field, value in _effective(provider, saved).items():
        setattr(settings, field, value)


async def load() -> None:
    for provider in FIELDS:
        apply(provider, await db.get_setting(provider) or {})


def secret_source(field: str, saved: dict, effective: str | None = None) -> str | None:
    if effective is None:
        effective = saved.get(field, _ENV[field])
    if not effective:
        return None
    return "pengaturan" if field in saved else "env"


def _view(provider: str, saved: dict) -> dict:
    values = _effective(provider, saved)
    public = {field: value for field, value in values.items() if field not in SECRET_FIELDS}
    if provider == "openwa":
        url = _url(public["openwa_url"])
        public["openwa_url"] = (
            str(url.copy_with(username=None, password=None, query=None, fragment=None)) if url is not None else ""
        )
    return {
        "values": public,
        "sources": {field: "pengaturan" if field in saved else "env" for field in public}
        | {field: secret_source(field, saved, values[field]) for field in values if field in SECRET_FIELDS},
    }


def _validate(field: str, raw: object) -> str:
    if not isinstance(raw, str) or len(raw) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise HTTPException(422, f"Periksa format {field.upper()}.")
    value = raw.strip()
    if not value:
        return ""
    if field == "openwa_api_key" and any(c.isspace() or not c.isascii() for c in value):
        raise HTTPException(422, "API key harus berupa teks tanpa spasi.")
    if field in ("email_from", "email_redirect_to"):
        try:
            validate_email(value, check_deliverability=False, allow_display_name=field == "email_from")
        except EmailNotValidError:
            raise HTTPException(422, f"Masukkan alamat email yang valid untuk {field.upper()}.") from None
    if field == "openwa_url":
        url = _url(value)
        if url is None or url.scheme not in ("http", "https") or not url.host or url.userinfo or url.query or url.fragment:
            raise HTTPException(422, "URL API OpenWA harus berupa alamat HTTP atau HTTPS tanpa kredensial, query, atau fragmen.")
        value = str(url).rstrip("/")
    if field == "openwa_session":
        try:
            value = str(UUID(value))
        except ValueError:
            raise HTTPException(422, "Masukkan ID sesi OpenWA dalam format UUID.") from None
    if field == "whatsapp_allowed_numbers":
        parts = [p.strip() for p in re.split(r"[,;]", value) if p.strip()]
        bad = [p for p in parts if not phone_mod.normalize(p)]
        if bad:
            raise HTTPException(422, f"Nomor WhatsApp tidak valid: {bad[0][:40]}. Gunakan format seperti 0812-3456-7890 atau +6281234567890.")
        value = ", ".join(parts)
    return value


def update(provider: str, saved: dict, changes: dict[str, object]) -> dict:
    result = {k: v for k, v in saved.items() if k not in RETIRED}  # other keys (Cal.com's api_key, length) stay
    for field, raw in changes.items():
        if field not in FIELDS[provider]:
            raise HTTPException(422, "Pengaturan tidak dikenal.")
        if raw is None:
            result.pop(field, None)
            continue
        value = _validate(field, raw)
        if not value and field in SECRET_FIELDS:
            continue
        if value == _ENV[field] or (field == "email_from" and not value):
            result.pop(field, None)
        else:
            result[field] = value
    if provider == "openwa":
        old_origin = _origin(saved.get("openwa_url", _ENV["openwa_url"]))
        new_origin = _origin(result.get("openwa_url", _ENV["openwa_url"]))
        key = changes.get("openwa_api_key")
        # Bind saved keys to their server even if the URL comes from the environment.
        if "openwa_api_key" in result and isinstance(key, str) and key.strip():
            if new_origin is None:
                raise HTTPException(422, "Isi URL API OpenWA sebelum menyimpan kunci akses.")
            result["openwa_key_origin"] = list(new_origin)
        elif old_origin != new_origin:
            result.pop("openwa_api_key", None)
        if "openwa_api_key" not in result:
            result.pop("openwa_key_origin", None)
    return result


@router.get("/{provider}")
async def get_settings(provider: Provider, _: User = Depends(require_hr)):
    return _view(provider, await db.get_setting(provider) or {})


@router.put("/{provider}")
async def put_settings(provider: Provider, changes: dict[str, object], user: User = Depends(require_hr)):
    async with LOCKS[provider]:
        saved = update(provider, await db.get_setting(provider) or {}, changes)
        await db.set_setting(provider, saved, user.id)
        apply(provider, saved)
    return _view(provider, saved)
