import asyncio
import logging
from functools import cache
from typing import Literal

from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel
from supabase import Client, create_client
from supabase_auth.errors import AuthApiError, AuthError, AuthRetryableError

from app import db
from app.config import settings

log = logging.getLogger(__name__)


class User(BaseModel):
    id: str
    role: Literal["hr", "ceo"]


@cache
def supabase() -> Client:
    return create_client(settings.supabase_url, settings.supabase_service_key)


async def current_user(authorization: str | None = Header(None)) -> User:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Sesi berakhir. Silakan masuk lagi.")
    try:
        res = await asyncio.to_thread(supabase().auth.get_user, token)
    except AuthRetryableError:  # GoTrue unreachable or timed out
        log.exception("Supabase auth lookup failed")
        raise HTTPException(503, "Layanan login sedang tidak tersedia. Coba lagi.")
    except AuthApiError as e:
        if e.status >= 500:
            log.exception("Supabase auth lookup failed")
            raise HTTPException(503, "Layanan login sedang tidak tersedia. Coba lagi.")
        raise HTTPException(401, "Sesi berakhir. Silakan masuk lagi.")
    except AuthError:
        raise HTTPException(401, "Sesi berakhir. Silakan masuk lagi.")
    except Exception:  # transport or config errors are not the caller's fault
        log.exception("Supabase auth lookup failed")
        raise HTTPException(503, "Layanan login sedang tidak tersedia. Coba lagi.")
    if res is None or res.user is None:
        raise HTTPException(401, "Sesi berakhir. Silakan masuk lagi.")
    async with db.pool.connection() as conn:
        cur = await conn.execute("select role from profiles where id = %s", (res.user.id,))
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(403, "Akun ini belum punya profil.")
    return User(id=res.user.id, role=row["role"])


async def require_hr(user: User = Depends(current_user)) -> User:
    if user.role != "hr":
        raise HTTPException(403, "Khusus HR")
    return user
