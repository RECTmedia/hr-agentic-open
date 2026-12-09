"""The CV portal: a job portal that serves candidates' CVs over MCP (Streamable HTTP + bearer token), e.g.
the mcp-cv server in this repo. HR sets its address and token in Pengaturan; MCP_CV_URL / MCP_CV_TOKEN are the
fallback. The token never leaves the API."""
import json
import logging
import re
from urllib.parse import urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from app import db
from app.config import settings

log = logging.getLogger(__name__)
KEY = "portal_mcp"


class PortalError(Exception):
    pass


def valid_url(url: str) -> bool:
    """https, or plain http to this machine (a local mcp-cv while developing)."""
    u = urlparse(url)
    local = u.hostname in ("localhost", "127.0.0.1", "::1")
    return bool(u.hostname) and (u.scheme == "https" or (u.scheme == "http" and local)) and not u.username


def origin(url: str) -> tuple:
    u = urlparse(url or "")
    return (u.scheme, u.hostname, u.port)


def alias_email(base_email: str, cv_id: str) -> str:
    """Turn 'kevin@gmail.com' + 'CV-0001' into 'kevin+cv-0001@gmail.com' so every imported CV stays unique."""
    local, _, domain = base_email.strip().partition("@")
    tag = re.sub(r"[^a-z0-9-]+", "-", cv_id.strip().lower()).strip("-") or "cv"
    sep = "-" if "+" in local else "+"
    return f"{local}{sep}{tag}@{domain}"


def apply_dummy_email(cvs: list[dict], base_email: str) -> list[dict]:
    """Rewrite returned portal CVs' email and cv_text to unique +alias addresses under `base_email`."""
    if not base_email:
        return cvs
    out: list[dict] = []
    for idx, cv in enumerate(cvs, 1):
        if not isinstance(cv, dict):
            out.append(cv)
            continue
        item = cv.copy()
        old_email = str(item.get("email") or "").strip()
        new_email = alias_email(base_email, str(item.get("id") or f"cv-{idx:04d}"))
        item["email"] = new_email
        if old_email and isinstance(item.get("cv_text"), str):
            item["cv_text"] = item["cv_text"].replace(old_email, new_email)
        out.append(item)
    return out


async def config() -> dict:
    """{"url", "token", "source", "dummy_email", "dummy_email_source"}."""
    saved = await db.get_setting(KEY) or {}
    if "dummy_email" in saved:
        dummy_email = saved["dummy_email"] or ""
        email_source = "pengaturan"
    elif settings.mcp_cv_email:
        dummy_email = settings.mcp_cv_email
        email_source = "env"
    else:
        dummy_email = ""
        email_source = None
    extra = {"dummy_email": dummy_email, "dummy_email_source": email_source}
    if saved.get("url"):
        token = saved.get("token") or ""
        if not token and settings.mcp_cv_token and origin(saved["url"]) == origin(settings.mcp_cv_url):
            token = settings.mcp_cv_token  # the .env address saved as is keeps its .env token
        return {"url": saved["url"], "token": token, "source": "pengaturan", **extra}
    if settings.mcp_cv_url:
        return {"url": settings.mcp_cv_url, "token": settings.mcp_cv_token, "source": "env", **extra}
    return {"url": "", "token": "", "source": None, **extra}


def _leaves(e: BaseException) -> list[BaseException]:
    """The real errors inside (nested) exception groups, and their causes."""
    out: list[BaseException] = []
    stack = [e]
    while stack:
        x = stack.pop()
        if isinstance(x, BaseExceptionGroup):
            stack.extend(x.exceptions)
        else:
            out.append(x)
            if x.__cause__ is not None:
                stack.append(x.__cause__)
    return out


async def call(tool: str, args: dict | None = None) -> dict:
    """One MCP tool call; every failure is a PortalError with a message HR can act on."""
    cfg = await config()
    if not cfg["url"]:
        raise PortalError("Portal CV belum diatur. Isi alamat dan token-nya di Pengaturan.")
    headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg["token"] else {}
    try:
        async with create_mcp_http_client(headers=headers, timeout=httpx.Timeout(30, read=60)) as http, \
                streamable_http_client(cfg["url"], http_client=http) as (read, write, _), \
                ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args or {})
    except Exception as e:  # httpx errors arrive wrapped in task groups; the type is enough to log
        log.warning("CV portal call %s failed: %s", tool, type(e).__name__)
        if any(isinstance(x, httpx.HTTPStatusError) and x.response.status_code in (401, 403) for x in _leaves(e)):
            raise PortalError("Portal CV menolak token. Periksa token di Pengaturan.") from e
        raise PortalError("Portal CV tidak bisa dihubungi. Periksa alamatnya di Pengaturan.") from e
    if result.isError:
        raise PortalError("Portal CV menolak permintaan ini.")
    if isinstance(result.structuredContent, dict) and result.structuredContent:
        data = result.structuredContent
        data = data.get("result", data) if set(data) == {"result"} else data
    else:
        try:
            data = json.loads(result.content[0].text)
        except (IndexError, AttributeError, ValueError) as e:
            raise PortalError("Jawaban portal CV tidak bisa dibaca.") from e
    if not isinstance(data, dict):
        raise PortalError("Jawaban portal CV tidak bisa dibaca.")
    if tool == "list_cvs" and cfg["dummy_email"] and isinstance(data.get("cvs"), list):
        data = {**data, "cvs": apply_dummy_email(data["cvs"], cfg["dummy_email"])}
    return data
