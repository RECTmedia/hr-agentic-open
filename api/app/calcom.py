import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from app import db, email
from app.config import settings
from app.pipeline import runner

log = logging.getLogger(__name__)


def booking_link(base: str, application_id: str, name: str | None, email: str | None) -> str:
    """The job's Cal.com link with the candidate prefilled and our ids in the metadata the webhook echoes back."""
    parts = urlsplit(base)
    # A pasted prefilled link would otherwise send two application ids, and Cal.com could match the wrong one.
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k not in ("name", "email") and not k.startswith("metadata[")
    ]
    if name and name.strip():
        query.append(("name", name.strip()))
    if email and email.strip():  # a WhatsApp-only candidate types it on Cal.com
        query.append(("email", email))
    query += [("metadata[application_id]", application_id), ("metadata[kind]", "interview")]
    return urlunsplit(parts._replace(query=urlencode(query)))


def format_when(start: datetime) -> str:
    local = start.astimezone(ZoneInfo("Asia/Jakarta"))
    days = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
    months = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
    return f"{days[local.weekday()]} {local.day} {months[local.month - 1]}, {local:%H}.{local:%M}"


STUCK_AFTER = timedelta(minutes=1)


async def match_application(payload: dict) -> str | None:
    metadata = payload.get("metadata")
    candidate = metadata.get("application_id") if isinstance(metadata, dict) else None
    try:
        application_id = str(UUID(candidate))
        if await db.get_application(application_id):
            return application_id
    except (ValueError, TypeError, AttributeError):
        pass  # not a UUID: fall back to the attendee emails
    attendees = payload.get("attendees")
    emails = [a["email"] for a in attendees if isinstance(a, dict) and isinstance(a.get("email"), str)] if isinstance(attendees, list) else []
    waiting = await db.applications_waiting_for_booking(emails) if emails else []
    return waiting[0] if len(waiting) == 1 else None


def _meeting_url(payload: dict) -> str | None:
    # Cal.com's own location first: metadata can be set by the candidate through a metadata[...] query param.
    metadata = payload.get("metadata")
    urls = (payload.get("location"), metadata.get("videoCallUrl") if isinstance(metadata, dict) else None)
    return next((u for u in urls if isinstance(u, str) and u.startswith("https://")), None)


def _times(payload: dict) -> tuple[datetime, datetime | None] | None:
    """None when startTime is missing or either time is not ISO 8601."""
    end = payload.get("endTime")
    try:
        return datetime.fromisoformat(payload["startTime"]), datetime.fromisoformat(end) if end else None
    except (KeyError, TypeError, ValueError):
        return None


async def _created(payload: dict) -> tuple[str | None, str]:
    application_id = await match_application(payload)
    if not application_id:
        return None, "unmatched"
    if known := await db.find_interview([payload["uid"]]):
        # A second event for a booking we already have. Still waiting a minute later means a restart cut in before the
        # run resumed (a duplicate delivery seconds apart is just in flight): resume it now.
        stuck = known["updated_at"] < datetime.now(timezone.utc) - STUCK_AFTER
        if stuck and "booked" in await runner.allowed_actions(application_id):
            runner.resume_later(application_id, "booked", None)
            return application_id, "booked"
        return application_id, "not_waiting"
    waiting = "booked" in await runner.allowed_actions(application_id)
    latest = await db.latest_interview(application_id)
    at_booked = (await db.get_application(application_id))["stage"] == "interview_booked"
    rebook = at_booked and latest is not None and latest["status"] == "cancelled"
    if not (waiting or rebook):
        return application_id, "not_waiting"
    start, end = _times(payload)
    await db.upsert_interview(application_id, payload["uid"], start, end, _meeting_url(payload))
    job_id = str((await db.get_application(application_id))["job_id"])
    if await db.book_slot_at(job_id, start, application_id):  # booked in Cal.com: chat never offers that slot again
        from app import calcom_api
        calcom_api.sync_later(job_id)
    if waiting:
        runner.resume_later(application_id, "booked", None)
        return application_id, "booked"
    return application_id, "rebooked"


async def _rescheduled(payload: dict) -> tuple[str | None, str]:
    interview = await db.find_interview([u for u in (payload.get("rescheduleUid"), payload["uid"]) if u])
    if not interview:
        return await _created(payload)
    start, end = _times(payload)
    await db.set_interview(
        interview["id"], calcom_uid=payload["uid"], start_at=start, end_at=end, meeting_url=_meeting_url(payload),
        status="booked",
    )
    return str(interview["application_id"]), "rescheduled"


def candidate_name(application: dict) -> str:
    contact = ((application.get("screen") or {}).get("contact") or {}).get("name")
    return next(n.strip() for n in (contact, application["candidate_name"], application["cv_filename"]) if n and n.strip())


def real_name(application: dict) -> str | None:
    """The candidate's name for a greeting, or None rather than greeting a file name."""
    name = candidate_name(application)
    return None if name == application["cv_filename"] else name


async def _cancelled(payload: dict) -> tuple[str | None, str]:
    interview = await db.find_interview([payload["uid"]])
    if not interview:
        return None, "unmatched"
    application_id = str(interview["application_id"])
    if interview["status"] == "cancelled":
        return application_id, "ignored"
    application = await db.get_application(application_id)
    name, title = candidate_name(application), application["job_title"]
    await email.send_staff_email(
        f"Wawancara dibatalkan: {name}, {title}",
        f"{name} membatalkan wawancara {title} yang terjadwal pada {format_when(interview['start_at'])} (WIB).\n\n"
        f"Kirim ulang link pemesanan jadwal dari papan lowongan: {settings.web_origin}/jobs/{application['job_id']}",
    )
    # After the send: if it fails, the retry still sees a booked interview and notifies HR (at worst twice).
    await db.set_interview(interview["id"], status="cancelled")
    return application_id, "cancelled"


async def handle_event(event: dict) -> tuple[str | None, str]:
    payload = event.get("payload")
    handler = {"BOOKING_CREATED": _created, "BOOKING_RESCHEDULED": _rescheduled, "BOOKING_CANCELLED": _cancelled}.get(
        event.get("triggerEvent")
    )
    # A malformed time is ignored rather than raised, so it never fails every cron sweep.
    if not handler or not isinstance(payload, dict) or not payload.get("uid") or not _times(payload):
        return None, "ignored"
    return await handler(payload)


async def apply_event(event_id: str, event: dict) -> bool:
    """Handle a stored event. False when it failed: its result stays NULL, so a redelivery or the cron sweep runs it again."""
    try:
        application_id, result = await handle_event(event)
        await db.set_calcom_event_result(event_id, application_id, result)
        return True
    except Exception as e:  # the type only: the message can carry the candidate's details
        log.error("handling Cal.com event %s failed: %s", event_id, type(e).__name__)
        return False
