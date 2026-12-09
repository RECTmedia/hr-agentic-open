"""Interview booking pages made in HR's Cal.com (API v2): each opened job can get its own event type
"Wawancara <job>", whose booking page becomes the job's interview link. HR sets the API key in Pengaturan
(CALCOM_API_KEY is the fallback); the key never leaves the API. Bookings come back through the account's webhook."""
import asyncio
import logging
import re

import httpx

from app import db
from app.config import settings

log = logging.getLogger(__name__)
KEY = "calcom"
BASE = "https://api.cal.com/v2"
EVENT_TYPES_VERSION = "2026-06-12"  # docs: event-type endpoints fall back to an older version without it
_http: httpx.AsyncBaseTransport | None = None  # tests swap in an httpx.MockTransport


class CalcomError(Exception):
    pass


async def config() -> dict:
    return resolve(await db.get_setting(KEY) or {})


def resolve(saved: dict) -> dict:
    """{"api_key", "length", "source": "pengaturan" | "env" | None}."""
    key = saved.get("api_key") or settings.calcom_api_key
    source = "pengaturan" if saved.get("api_key") else ("env" if settings.calcom_api_key else None)
    return {"api_key": key, "length": int(saved.get("length") or 30), "source": source}


async def _request(method: str, path: str, version: str | None = None, **kw) -> dict:
    cfg = await config()
    if not cfg["api_key"]:
        raise CalcomError("API key Cal.com belum diisi di Pengaturan")
    headers = {"Authorization": f"Bearer {cfg['api_key']}", **({"cal-api-version": version} if version else {})}
    try:
        async with httpx.AsyncClient(base_url=BASE, transport=_http, timeout=20, headers=headers) as c:
            r = await c.request(method, path, **kw)
    except httpx.HTTPError as e:
        raise CalcomError("Cal.com tidak bisa dihubungi") from e
    if r.status_code in (401, 403):
        raise CalcomError("Cal.com menolak API key. Periksa key di Pengaturan")
    if r.status_code >= 400:
        raise CalcomError(f"Cal.com menolak permintaan ({r.status_code})")
    try:
        body = r.json()
    except ValueError as e:
        raise CalcomError("Jawaban Cal.com tidak bisa dibaca") from e
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise CalcomError("Jawaban Cal.com tidak bisa dibaca")
    return data


async def _request_list(method: str, path: str, version: str | None = None, **kw) -> list:
    """As _request, for endpoints whose data is a list."""
    cfg = await config()
    if not cfg["api_key"]:
        raise CalcomError("API key Cal.com belum diisi di Pengaturan")
    headers = {"Authorization": f"Bearer {cfg['api_key']}", **({"cal-api-version": version} if version else {})}
    try:
        async with httpx.AsyncClient(base_url=BASE, transport=_http, timeout=20, headers=headers) as c:
            r = await c.request(method, path, **kw)
    except httpx.HTTPError as e:
        raise CalcomError("Cal.com tidak bisa dihubungi") from e
    if r.status_code >= 400:
        raise CalcomError(f"Cal.com menolak permintaan ({r.status_code})")
    try:
        data = r.json().get("data")
    except (ValueError, AttributeError) as e:
        raise CalcomError("Jawaban Cal.com tidak bisa dibaca") from e
    if not isinstance(data, list):
        raise CalcomError("Jawaban Cal.com tidak bisa dibaca")
    return data


async def me() -> dict:
    return await _request("GET", "/me")


def slug_for(title: str, job_id: str) -> str:
    """'wawancara-finance-manager-1a2b3c': readable, and the job id part keeps two same-titled jobs apart."""
    words = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    return f"wawancara-{words or 'lowongan'}-{job_id.replace('-', '')[:6]}"


async def create_interview_page(job_id: str, title: str) -> str:
    """Creates the event type and returns its public booking page (its id is kept for the slot schedule)."""
    cfg = await config()
    slug = slug_for(title, job_id)
    data = await _request("POST", "/event-types", EVENT_TYPES_VERSION, json={
        "title": f"Wawancara {title}"[:120], "slug": slug, "lengthInMinutes": cfg["length"],
        "description": f"Wawancara untuk lowongan {title}. Pilih waktu yang cocok untuk Anda.",
    })
    if isinstance(data.get("id"), int):
        await db.set_calcom_ids(job_id, event_type_id=data["id"])
    url = data.get("bookingUrl")
    if not (isinstance(url, str) and url.startswith("https://")):
        username = (await me()).get("username")
        if not username:
            raise CalcomError("Cal.com tidak mengirim alamat halaman pemesanan")
        url = f"https://cal.com/{username}/{data.get('slug') or slug}"
    return url


async def ensure_interview_link(job_id: str) -> str | None:
    """Gives an opened job without an interview link its own booking page. Never stops the job from opening:
    no key, or Cal.com failing, leaves the link empty for HR to fill in (logged)."""
    job = await db.get_job(job_id)
    if job is None or job["interview_link"] or not (await config())["api_key"]:
        return None
    try:
        url = await create_interview_page(job_id, job["title"])
    except CalcomError as e:
        log.warning("Cal.com page for job %s not made: %s", job_id, e)
        return None
    await db.set_interview_link(job_id, url)
    sync_later(job_id)  # open it only at the job's slots
    return url


# --- The job's Cal.com page opens only at its free interview slots (6 Dec 2026) -------------------------------------
SCHEDULES_VERSION = "2024-06-11"  # docs: the schedule endpoints need exactly this cal-api-version
# shortcut: the docs don't say an empty weekly availability means "none" (left out, it is Mon-Fri 09-17), so the
# weekly hours are one minute on Sunday, shorter than any interview: nothing bookable. Confirm on Cal.com once.
NO_WEEKLY_HOURS = [{"days": ["Sunday"], "startTime": "00:00", "endTime": "00:01"}]
_syncs: set[asyncio.Task] = set()


def slot_overrides(slots: list[dict]) -> list[dict]:
    """Each free slot as a Cal.com date override in Jakarta time (the schedule's time zone)."""
    from zoneinfo import ZoneInfo
    wib = ZoneInfo("Asia/Jakarta")
    out = []
    for s in slots:
        start, end = s["start_at"].astimezone(wib), s["end_at"].astimezone(wib)
        out.append({"date": f"{start:%Y-%m-%d}", "startTime": f"{start:%H:%M}", "endTime": f"{end:%H:%M}"})
    return out


async def _event_type_id(job: dict) -> int | None:
    """Ours when we made the page; otherwise looked up by the slug at the end of the job's cal.com link."""
    if job.get("calcom_event_type_id"):
        return int(job["calcom_event_type_id"])
    link = (job.get("interview_link") or "").rstrip("/")
    if "cal.com/" not in link:
        return None
    username = (await me()).get("username")
    found = await _request_list("GET", "/event-types", EVENT_TYPES_VERSION,
                                params={"username": username, "eventSlug": link.rsplit("/", 1)[-1]})
    if not found or not isinstance(found[0].get("id"), int):
        return None
    await db.set_calcom_ids(str(job["id"]), event_type_id=found[0]["id"])
    return found[0]["id"]


async def sync_slots(job_id: str) -> bool:
    """The job's Cal.com page offers exactly its free slots: anything else cannot be booked there. True when synced.
    Never raises: no key, no Cal.com link, or Cal.com failing leaves the page as it was (logged)."""
    if not (await config())["api_key"]:
        return False
    job = await db.get_job(job_id)
    if job is None or job["status"] == "closed":
        return False
    try:
        event_type = await _event_type_id(job)
        if event_type is None:
            return False
        overrides = slot_overrides(await db.free_slots(job_id, limit=200))
        if job.get("calcom_schedule_id"):
            await _request("PATCH", f"/schedules/{job['calcom_schedule_id']}", SCHEDULES_VERSION,
                           json={"availability": NO_WEEKLY_HOURS, "overrides": overrides})
            return True
        schedule = await _request("POST", "/schedules", SCHEDULES_VERSION, json={
            "name": f"Slot wawancara {job['title']}"[:100], "timeZone": "Asia/Jakarta", "isDefault": False,
            "availability": NO_WEEKLY_HOURS, "overrides": overrides})
        await db.set_calcom_ids(job_id, schedule_id=schedule["id"])
        await _request("PATCH", f"/event-types/{event_type}", EVENT_TYPES_VERSION, json={"scheduleId": schedule["id"]})
        return True
    except (CalcomError, KeyError) as e:
        log.warning("Cal.com slots for job %s not synced: %s", job_id, e)
        return False


def sync_later(job_id: str) -> None:
    """In the background: a slot change never waits on Cal.com."""
    task = asyncio.create_task(sync_slots(job_id))
    _syncs.add(task)
    task.add_done_callback(_syncs.discard)


# --- A backup for the booking webhook (A: hourly reconciliation, B: a check before each reminder) ---------------
BOOKINGS_VERSION = "2026-05-01"  # docs: GET /v2/bookings needs exactly this cal-api-version
RECENT_CANCELLATIONS = 7  # days of cancelled bookings looked at
MAX_PAGES = 5  # 100 bookings a page: enough for a demo account, bounded for a busy one


def _ours(booking: dict) -> str | None:
    """The application id, only for bookings made from our own booking links (metadata the link sets)."""
    meta = booking.get("metadata")
    if isinstance(meta, dict) and meta.get("kind") == "interview" and isinstance(meta.get("application_id"), str):
        return meta["application_id"]
    return None


def as_event(booking: dict) -> dict | None:
    """A Cal.com booking (API v2) in the webhook's shape, so calcom.handle_event treats it exactly as a webhook.
    None for a booking that needs nothing: the old half of a reschedule is cancelled, but HR must not be told so."""
    status = booking.get("status")
    if status == "cancelled" and booking.get("rescheduledToUid"):
        return None
    if status in ("rejected", "pending", "awaiting_host"):
        return None
    trigger = ("BOOKING_CANCELLED" if status == "cancelled"
               else "BOOKING_RESCHEDULED" if booking.get("rescheduledFromUid") else "BOOKING_CREATED")
    return {"triggerEvent": trigger, "payload": {
        "uid": booking.get("uid"), "startTime": booking.get("start"), "endTime": booking.get("end"),
        "metadata": booking.get("metadata"), "attendees": booking.get("attendees"), "location": booking.get("location"),
        "rescheduleUid": booking.get("rescheduledFromUid"),
    }}


async def _bookings(**params) -> list[dict]:
    """All pages of GET /v2/bookings (cursor pagination), at most MAX_PAGES."""
    out, cursor = [], None
    for _ in range(MAX_PAGES):
        q = {**params, "limit": 100, **({"cursor": cursor} if cursor else {})}
        cfg = await config()
        headers = {"Authorization": f"Bearer {cfg['api_key']}", "cal-api-version": BOOKINGS_VERSION}
        try:
            async with httpx.AsyncClient(base_url=BASE, transport=_http, timeout=20, headers=headers) as c:
                r = await c.get("/bookings", params=q)
        except httpx.HTTPError as e:
            raise CalcomError("Cal.com tidak bisa dihubungi") from e
        if r.status_code >= 400:
            raise CalcomError(f"Cal.com menolak permintaan ({r.status_code})")
        try:
            body = r.json()
        except ValueError as e:
            raise CalcomError("Jawaban Cal.com tidak bisa dibaca") from e
        page = body.get("data") if isinstance(body, dict) else None
        out += [b for b in page if isinstance(b, dict)] if isinstance(page, list) else []
        cursor = ((body.get("pagination") or {}) if isinstance(body, dict) else {}).get("nextCursor")
        if not cursor:
            break
    return out


async def _apply(bookings: list[dict]) -> int:
    """Runs our bookings through the webhook's path; the fixed fingerprint keeps a late webhook from running twice."""
    import hashlib
    import json

    from app import calcom
    done = 0
    for b in bookings:
        if not _ours(b) or not (event := as_event(b)) or not b.get("uid"):
            continue
        raw = json.dumps(event, sort_keys=True).encode()
        digest = hashlib.sha256(raw).hexdigest()
        event_id = await db.store_calcom_event(digest, event["triggerEvent"], event)
        to_handle = event_id or await db.unhandled_calcom_event(digest)
        if to_handle and await calcom.apply_event(to_handle, event):
            done += 1
    return done


async def reconcile() -> int:
    """A: the bookings Cal.com has, applied as if their webhooks had arrived. 0 when Cal.com isn't set."""
    from datetime import datetime, timedelta, timezone
    if not (await config())["api_key"]:
        return 0
    since = (datetime.now(timezone.utc) - timedelta(days=RECENT_CANCELLATIONS)).isoformat().replace("+00:00", "Z")
    bookings = await _bookings(status="upcoming") + await _bookings(status="cancelled", afterUpdatedAt=since)
    return await _apply(bookings)


async def booked_already(application_id: str, email: str | None) -> bool:
    """B: asks Cal.com whether this candidate booked from their link; a found booking is applied right away."""
    if not email or not (await config())["api_key"]:
        return False
    found = [b for b in await _bookings(status="upcoming", attendeeEmail=email) if _ours(b) == application_id]
    if found:
        async with _check:
            await _apply(found)
    return bool(found)


# Poll Cal.com bookings every ~2 minutes without requiring a webhook or an outside cron. Plain code, no AI.
WATCH_EVERY = 120  # seconds
_check = asyncio.Lock()  # the watch, HR's "Cek booking sekarang" and the cron never apply the same booking at once


async def check_now() -> int:
    async with _check:
        return await reconcile()


async def watch_once() -> int:
    """Only while Cal.com is set and some candidate still has an open invitation: no idle calls to Cal.com."""
    if not (await config())["api_key"] or not await db.has_open_invites():
        return 0
    return await check_now()


async def watch() -> None:
    while True:
        await asyncio.sleep(WATCH_EVERY)
        try:
            await watch_once()
        except Exception as e:  # the type only: a message can carry candidate details
            log.warning("Cal.com booking check skipped: %s", type(e).__name__)
