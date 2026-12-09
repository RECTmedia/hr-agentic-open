"""The job's Cal.com page opens only at its free interview slots (6 Dec 2026): a schedule with no weekly hours and one
date override per free slot, assigned to the job's event type and kept in step whenever the slots change."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import calcom_api, db
from tests.conftest import _open_job
from tests.test_calcom_api import KEY


@pytest.fixture
def cal(monkeypatch):
    seen = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/v2/me":
            return httpx.Response(200, json={"status": "success", "data": {"username": "hr-rect"}})
        if req.url.path == "/v2/event-types" and req.method == "GET":
            return httpx.Response(200, json={"status": "success", "data": [{"id": 77, "slug": req.url.params["eventSlug"]}]})
        if req.url.path == "/v2/schedules" and req.method == "POST":
            return httpx.Response(201, json={"status": "success", "data": {"id": 501}})
        return httpx.Response(200, json={"status": "success", "data": {"id": 0}})
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(handle))
    return seen


async def _key():
    await db.set_setting(calcom_api.KEY, {"api_key": KEY, "length": 30}, None)


def test_each_free_slot_becomes_a_jakarta_date_override():
    start = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)  # 10.00 WIB
    assert calcom_api.slot_overrides([{"start_at": start, "end_at": start + timedelta(minutes=45)}]) == [
        {"date": "2026-12-10", "startTime": "10:00", "endTime": "10:45"}]


async def test_the_page_opens_only_at_free_slots_and_follows_them(db_pool, cal):
    await _key()
    job = await _open_job()  # three free slots, and the link https://cal.com/ceo+hr
    await db.set_interview_link(job, "https://cal.com/hr-rect/wawancara-finance")
    assert await calcom_api.sync_slots(job) is True
    calls = [(r.method, r.url.path) for r in cal]
    assert calls == [("GET", "/v2/me"), ("GET", "/v2/event-types"), ("POST", "/v2/schedules"), ("PATCH", "/v2/event-types/77")]
    made = json.loads(cal[2].content)
    assert cal[2].headers["cal-api-version"] == "2024-06-11" and made["timeZone"] == "Asia/Jakarta" and made["isDefault"] is False
    assert made["availability"] == calcom_api.NO_WEEKLY_HOURS and len(made["overrides"]) == 3
    assert json.loads(cal[3].content) == {"scheduleId": 501} and cal[3].headers["cal-api-version"] == "2026-06-12"
    assert (await db.get_job(job))["calcom_schedule_id"] == 501
    # a slot is taken: the schedule is replaced with the two still free
    free = await db.free_slots(job)
    application = await db.create_application(job, f"{job}/cv.pdf", "cv.pdf", "application/pdf")
    assert await db.book_slot_at(job, free[0]["start_at"], application)
    cal.clear()
    assert await calcom_api.sync_slots(job) is True
    assert [(r.method, r.url.path) for r in cal] == [("PATCH", "/v2/schedules/501")]
    assert len(json.loads(cal[0].content)["overrides"]) == 2


async def test_no_key_or_no_calcom_link_changes_nothing(db_pool, cal):
    job = await _open_job()
    assert await calcom_api.sync_slots(job) is False and cal == []  # no key
    await _key()
    await db.set_interview_link(job, "https://calendly.com/hr/wawancara")
    assert await calcom_api.sync_slots(job) is False and cal == []  # not a Cal.com page
