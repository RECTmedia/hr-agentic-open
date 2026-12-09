"""Azz's restart gaps: a booking stored just before a restart still gets its Bahan wawancara, and an invite that went
out before a restart is not sent a second time when the step re-runs."""
import asyncio
from datetime import datetime, timezone

import pytest

from app import calcom, db
from app.pipeline import graph, runner
from tests.conftest import to_invited, to_ready, wait_for_stage

WHEN = datetime(2026, 12, 10, 3, tzinfo=timezone.utc)


async def _briefs(app_id: str) -> int:
    async with db.pool.connection() as conn:
        return (await (await conn.execute(
            "select count(*) as n from ai_runs where application_id = %s and step = 'brief'", (app_id,))).fetchone())["n"]


async def test_a_booking_stored_before_a_restart_is_resumed_at_startup(app_id, sent_invites):
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await db.upsert_interview(app_id, "b-1", WHEN, None, None)  # then the API died before the run resumed
    assert await runner.recover_stuck() >= 1
    assert await wait_for_stage(app_id, "interview_booked", 5)
    await asyncio.gather(*runner._tasks)
    assert await _briefs(app_id) == 1


async def test_the_next_cal_com_check_also_resumes_it(app_id, sent_invites):
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await db.upsert_interview(app_id, "b-1", WHEN, None, None)
    async with db.pool.connection() as conn:  # stored over a minute ago and never resumed: stuck, not in flight
        await conn.execute("update interviews set updated_at = now() - interval '5 minutes' where calcom_uid = 'b-1'")
    payload = {"uid": "b-1", "startTime": "2026-12-10T03:00:00Z", "metadata": {"application_id": app_id}}
    assert await calcom.handle_event({"triggerEvent": "BOOKING_CREATED", "payload": payload}) == (app_id, "booked")
    assert await wait_for_stage(app_id, "interview_booked", 5)
    await asyncio.gather(*runner._tasks)
    assert await calcom.handle_event({"triggerEvent": "BOOKING_CREATED", "payload": payload}) == (app_id, "not_waiting")
    assert await _briefs(app_id) == 1


async def test_an_invite_sent_before_a_crash_is_not_sent_again(app_id, sent_invites, monkeypatch):
    await runner.run_screening(app_id)
    await to_ready(app_id)
    real = db.set_stage
    crashed = []

    async def crash_once(application_id, stage, *a, **k):
        if stage == "interview_invited" and not crashed:
            crashed.append(1)
            raise RuntimeError("API stopped")  # after the email went out, before the step was recorded
        return await real(application_id, stage, *a, **k)
    monkeypatch.setattr(graph.db, "set_stage", crash_once)
    with pytest.raises(RuntimeError):
        await runner.resume(app_id, "invite", None)
    assert len(sent_invites) == 1
    await runner.recover_stuck()  # the next start re-runs the step
    await asyncio.gather(*runner._tasks)
    assert (await db.get_application(app_id))["stage"] == "interview_invited" and len(sent_invites) == 1
    await runner.resume(app_id, "resend", None)  # HR's own "Kirim ulang link" is a new action: it does send
    assert len(sent_invites) == 2
