"""A backup for the Cal.com webhook: bookings pulled from the API (A) and a check before each reminder (B)."""
import asyncio

import httpx
import pytest

from app import calcom_api, db
from app.config import settings
from app.pipeline import runner
from tests.test_reminders import SECRET, _backdate, _invited, _run

KEY = "cal_live_" + "x" * 30


def _booking(app_id, uid="b1", status="accepted", start="2026-12-10T03:00:00Z", **extra):
    return {"id": 1, "uid": uid, "status": status, "start": start, "end": "2026-12-10T03:30:00Z",
            "metadata": {"application_id": app_id, "kind": "interview"}, "location": "https://cal.com/video/x",
            "attendees": [{"name": "Ani", "email": "a@example.com"}], **extra}


@pytest.fixture
async def calcom(client, as_user, hr_user, monkeypatch):
    """Cal.com set in Pengaturan, answering GET /v2/bookings from `pages[status]`. On teardown it waits for the
    pipeline runs a found booking starts: hr_user's teardown wipes the tables with a blocking call, which would
    otherwise wait on those runs' locks while blocking the loop they need to finish."""
    as_user(hr_user)
    await client.put("/settings/calcom", json={"api_key": KEY})
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    pages: dict[str, list] = {"upcoming": [], "cancelled": []}
    seen = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        rows = pages.get(req.url.params.get("status"), [])
        if email := req.url.params.get("attendeeEmail"):
            rows = [b for b in rows if any(a["email"] == email for a in b["attendees"])]
        return httpx.Response(200, json={"status": "success", "data": rows, "pagination": {"nextCursor": None, "hasMore": False}})
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(handle))
    yield pages, seen
    await asyncio.gather(*runner._tasks)


async def test_a_booking_whose_webhook_never_came_is_picked_up_once(client, app_id, calcom, sent_reminders):
    pages, seen = calcom
    await _invited(app_id)
    pages["upcoming"] = [_booking(app_id)]
    await _run(client)
    assert seen[0].headers["cal-api-version"] == "2026-05-01"
    from tests.conftest import wait_for_stage
    assert await wait_for_stage(app_id, "interview_booked", 5)
    assert (await db.latest_interview(app_id))["calcom_uid"] == "b1"
    await _run(client)  # the next hour: nothing new
    async with db.pool.connection() as conn:
        n = (await (await conn.execute("select count(*) as n from calcom_events")).fetchone())["n"]
    assert n == 1


async def test_other_bookings_in_the_account_are_left_alone(client, app_id, calcom):
    pages, _ = calcom
    await _invited(app_id)
    pages["upcoming"] = [{**_booking(app_id), "metadata": {}}]  # e.g. a sales call in the same Cal.com
    await _run(client)
    assert (await db.get_application(app_id))["stage"] == "interview_invited"


async def test_the_old_half_of_a_reschedule_is_not_reported_as_cancelled(app_id):
    assert calcom_api.as_event(_booking(app_id, status="cancelled", rescheduledToUid="b2")) is None
    moved = calcom_api.as_event(_booking(app_id, uid="b2", rescheduledFromUid="b1"))
    assert moved["triggerEvent"] == "BOOKING_RESCHEDULED" and moved["payload"]["rescheduleUid"] == "b1"
    assert calcom_api.as_event(_booking(app_id, status="cancelled"))["triggerEvent"] == "BOOKING_CANCELLED"


async def test_no_reminder_for_someone_who_already_booked(client, app_id, calcom, sent_reminders, monkeypatch):
    pages, _ = calcom
    await _invited(app_id)
    await _backdate(app_id, 2 * 24 * 60 + 1)
    monkeypatch.setattr(calcom_api, "reconcile", _none)  # only B, so the test shows B on its own
    pages["upcoming"] = [_booking(app_id)]
    r = await _run(client)
    assert r.json()["sent"] == 0 and sent_reminders == []


async def test_without_calcom_or_with_calcom_down_reminders_still_go(client, app_id, calcom, sent_reminders, monkeypatch):
    await _invited(app_id)
    await _backdate(app_id, 2 * 24 * 60 + 1)
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(lambda req: httpx.Response(503, json={})))
    r = await _run(client)
    assert r.status_code == 200 and r.json()["sent"] == 1


async def _none():
    return 0


# Periodic Cal.com check (~2 minutes) while an invitation is open, "Cek booking sekarang", and "Tandai sudah terjadwal".

async def _events() -> int:
    async with db.pool.connection() as conn:
        return (await (await conn.execute("select count(*) as n from calcom_events")).fetchone())["n"]


async def test_the_watch_asks_cal_com_only_while_an_invitation_is_open(client, app_id, calcom):
    from tests.conftest import wait_for_stage
    pages, seen = calcom
    assert await calcom_api.watch_once() == 0 and seen == []  # nobody invited: Cal.com isn't called at all
    await _invited(app_id)
    pages["upcoming"] = [_booking(app_id)]
    await calcom_api.watch_once()
    assert await wait_for_stage(app_id, "interview_booked", 5)
    seen.clear()
    await calcom_api.watch_once()
    assert seen == []  # booked: no invitation left open


async def test_check_now_and_the_watch_together_still_book_once(client, app_id, calcom):
    pages, _ = calcom
    await _invited(app_id)
    pages["upcoming"] = [_booking(app_id)]
    r, _ = await asyncio.gather(client.post(f"/applications/{app_id}/check-booking"), calcom_api.watch_once())
    assert r.status_code == 200 and r.json() == {"booked": True}
    await asyncio.gather(*runner._tasks)
    async with db.pool.connection() as conn:
        n = (await (await conn.execute("select count(*) as n from interviews where application_id = %s", (app_id,))).fetchone())["n"]
    assert n == 1 and await _events() == 1


async def test_check_booking_needs_cal_com_and_says_when_nothing_is_booked(client, app_id, calcom):
    await _invited(app_id)
    assert (await client.post(f"/applications/{app_id}/check-booking")).json() == {"booked": False}
    await client.put("/settings/calcom", json={"clear_key": True})
    r = await client.post(f"/applications/{app_id}/check-booking")
    assert r.status_code == 400 and "Tandai sudah terjadwal" in r.json()["detail"]


async def test_hr_marks_a_booking_by_hand_once(client, app_id, calcom):
    from tests.conftest import wait_for_stage
    body = {"start_at": "2026-12-10T10:00:00+07:00", "meeting_url": "https://meet.example.com/abc"}
    assert (await client.post(f"/applications/{app_id}/mark-booked", json=body)).status_code == 409  # not invited yet
    await _invited(app_id)
    assert (await client.post(f"/applications/{app_id}/mark-booked", json={**body, "meeting_url": "http://x.test"})).status_code == 422
    assert (await client.post(f"/applications/{app_id}/mark-booked", json={"start_at": "2026-12-10T10:00:00"})).status_code == 422
    assert (await client.post(f"/applications/{app_id}/mark-booked", json=body)).status_code == 200
    assert await wait_for_stage(app_id, "interview_booked", 5)
    latest = await db.latest_interview(app_id)
    assert latest["calcom_uid"].startswith("manual-") and latest["meeting_url"] == "https://meet.example.com/abc"
    assert (await client.post(f"/applications/{app_id}/mark-booked", json=body)).status_code == 409  # already booked
