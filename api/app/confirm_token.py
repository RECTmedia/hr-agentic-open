"""The candidate's confirmation link: a random token whose sha256 is all the database keeps."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.reports.render import WIB

SEND_HOURS = range(8, 20)  # messages the agent starts go out 08.00-20.00 WIB only


def next_send_time(now: datetime) -> datetime | None:
    """None when an agent-started message may go out now; otherwise the next 08.00 WIB."""
    local = now.astimezone(WIB)
    if local.hour in SEND_HOURS:
        return None
    start = local.replace(hour=SEND_HOURS.start, minute=0, second=0, microsecond=0)
    return start if local.hour < SEND_HOURS.start else start + timedelta(days=1)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> tuple[str, str, datetime]:
    """(raw token for the link, its hash for the database, when it expires)."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token), datetime.now(timezone.utc) + timedelta(days=settings.confirm_link_days)


def link(token: str) -> str:
    return f"{settings.web_origin}/konfirmasi/{token}"
