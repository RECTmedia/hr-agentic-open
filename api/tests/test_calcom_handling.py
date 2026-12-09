import asyncio
import json
from datetime import datetime, timezone

import pytest

from app import calcom, db
from app.config import settings
from app.pipeline import runner
from tests.test_calcom_webhook import fixture_body, post, secret, sign  # noqa: F401  (secret is a fixture)
from tests.conftest import to_invited


@pytest.fixture
def resumed(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, "resume_later", lambda *args: calls.append(args))
    return calls


def body_of(name: str, application_id: str | None = None, createdAt: str | None = None, **payload) -> bytes:
    event = json.loads(fixture_body(name))
    if application_id:
        event["payload"]["metadata"]["application_id"] = application_id
    else:
        event["payload"]["metadata"].pop("application_id")
    if createdAt:
        event["createdAt"] = createdAt
    event["payload"].update(payload)
    return json.dumps(event).encode()


async def send(client, body: bytes) -> dict:
    r = await post(client, body, sign(body))
    assert r.status_code == 200
    return r.json()


async def events() -> list[dict]:
    async with db.pool.connection() as conn:
        cur = await conn.execute("select * from calcom_events order by received_at")
        return await cur.fetchall()


async def interviews() -> list[dict]:
    async with db.pool.connection() as conn:
        cur = await conn.execute("select * from interviews order by created_at, id")
        return await cur.fetchall()


async def invited(application_id: str) -> None:
    await runner.run_screening(application_id)
    await to_invited(application_id)


def seed(application_id: str, uid: str, **kw):
    return db.upsert_interview(
        application_id, uid, kw.get("start", "2026-12-10T03:00:00Z"), "2026-12-10T03:30:00Z", "https://meet/x"
    )


async def test_created_with_metadata_books_and_resumes(client, secret, app_id, resumed):
    await invited(app_id)
    await send(client, body_of("booking_created.json", app_id))
    [row] = await interviews()
    assert str(row["application_id"]) == app_id and row["calcom_uid"] == "bk-original-111"
    assert row["status"] == "booked"
    assert row["start_at"] == datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
    assert row["end_at"] == datetime(2026, 12, 10, 3, 30, tzinfo=timezone.utc)
    assert row["meeting_url"] == "https://app.cal.com/video/abc123"
    assert resumed == [(app_id, "booked", None)]
    [event] = await events()
    assert (event["result"], str(event["application_id"])) == ("booked", app_id)


async def test_booking_webhook_runs_brief_and_emails_staff_once(client, secret, app_id, sent_staff):
    await invited(app_id)
    await send(client, body_of("booking_created.json", app_id))  # resume_later is real here
    await asyncio.gather(*runner._tasks)
    application = await db.get_application(app_id)
    assert application["stage"] == "interview_booked"
    assert application["brief"]["summary"] == "Ringkasan" and application["brief_error"] is None
    [(subject, _)] = sent_staff
    assert subject == "Bahan wawancara siap: Ani, Finance Manager"
    assert await runner.paused_step(app_id) == "interview_decision"


async def test_created_without_metadata_matches_by_email(client, secret, app_id, resumed):
    await invited(app_id)
    event = json.loads(body_of("booking_created.json"))
    event["payload"]["attendees"][0]["email"] = "A@Example.com"  # the candidate is a@example.com
    await send(client, json.dumps(event).encode())
    assert [str(r["application_id"]) for r in await interviews()] == [app_id]
    assert resumed == [(app_id, "booked", None)]


async def test_ambiguous_email_is_unmatched(client, secret, two_app_ids, resumed):
    for a in two_app_ids:
        await invited(a)
    event = json.loads(body_of("booking_created.json"))
    event["payload"]["attendees"][0]["email"] = "a@example.com"
    await send(client, json.dumps(event).encode())
    assert await interviews() == [] and resumed == []
    [row] = await events()
    assert (row["result"], row["application_id"]) == ("unmatched", None)


async def test_booking_twice_resumes_once(client, secret, app_id, resumed):
    await invited(app_id)
    await send(client, body_of("booking_created.json", app_id))
    await send(client, body_of("booking_created.json", app_id, createdAt="2026-12-03T08:00:01.000Z"))
    assert len(await interviews()) == 1
    assert resumed == [(app_id, "booked", None)]
    assert [e["result"] for e in await events()] == ["booked", "not_waiting"]


async def test_booking_for_rejected_candidate_changes_nothing(client, secret, app_id, resumed):
    await invited(app_id)
    await runner.resume(app_id, "reject", None)
    await send(client, body_of("booking_created.json", app_id))
    assert await interviews() == [] and resumed == []
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert (await events())[0]["result"] == "not_waiting"


async def test_reschedule_updates_time_without_new_brief(client, secret, app_id, resumed):
    await invited(app_id)
    await seed(app_id, "bk-original-111")
    await send(client, body_of("booking_rescheduled.json", app_id))
    [row] = await interviews()
    assert row["calcom_uid"] == "bk-new-222"
    assert row["start_at"] == datetime(2026, 12, 11, 4, 0, tzinfo=timezone.utc)
    assert row["end_at"] == datetime(2026, 12, 11, 4, 30, tzinfo=timezone.utc)
    assert row["updated_at"] > row["created_at"]
    assert resumed == []
    assert (await events())[0]["result"] == "rescheduled"


async def test_cancel_marks_cancelled_and_emails_hr(client, secret, app_id, resumed, sent_staff):
    await invited(app_id)
    await seed(app_id, "bk-original-111")
    await send(client, body_of("booking_cancelled.json", app_id))
    [row] = await interviews()
    assert row["status"] == "cancelled"
    job_id = str((await db.get_application(app_id))["job_id"])
    [(subject, body)] = sent_staff
    assert subject == "Wawancara dibatalkan: Ani, Finance Manager"
    assert body == (
        "Ani membatalkan wawancara Finance Manager yang terjadwal pada Kam 10 Des, 10.00 (WIB).\n\n"
        f"Kirim ulang link pemesanan jadwal dari papan lowongan: http://localhost:3000/jobs/{job_id}"
    )
    assert (await events())[0]["result"] == "cancelled" and resumed == []


async def test_cancel_twice_emails_once(client, secret, app_id, sent_staff):
    await invited(app_id)
    await seed(app_id, "bk-original-111")
    await send(client, body_of("booking_cancelled.json", app_id))
    await send(client, body_of("booking_cancelled.json", app_id, createdAt="2026-12-05T08:00:01.000Z"))
    assert len(sent_staff) == 1
    assert [e["result"] for e in await events()] == ["cancelled", "ignored"]


async def test_failed_cancellation_notice_is_retried(client, secret, app_id, sent_staff, monkeypatch):
    await invited(app_id)
    await seed(app_id, "bk-original-111")
    body = body_of("booking_cancelled.json", app_id)

    async def boom(subject, text):
        raise RuntimeError("Resend 429")
    real = calcom.email.send_staff_email
    monkeypatch.setattr(calcom.email, "send_staff_email", boom)
    assert (await post(client, body, sign(body))).status_code == 500
    assert (await events())[0]["result"] is None
    assert (await interviews())[0]["status"] == "booked"

    monkeypatch.setattr(calcom.email, "send_staff_email", real)  # the sent_staff recorder
    await send(client, body)
    assert len(sent_staff) == 1
    assert (await interviews())[0]["status"] == "cancelled"
    assert (await events())[0]["result"] == "cancelled"


async def test_cancel_of_unknown_booking_is_unmatched(client, secret, app_id, sent_staff):
    await send(client, body_of("booking_cancelled.json", app_id))
    assert sent_staff == [] and (await events())[0]["result"] == "unmatched"


async def test_rebook_after_cancel_stores_new_interview(client, secret, app_id, resumed):
    await invited(app_id)
    await runner.resume(app_id, "booked", None)
    await seed(app_id, "bk-old-000")
    await db.set_interview((await db.latest_interview(app_id))["id"], status="cancelled")
    await send(client, body_of("booking_created.json", app_id))
    latest = await db.latest_interview(app_id)
    assert (latest["calcom_uid"], latest["status"]) == ("bk-original-111", "booked")
    assert len(await interviews()) == 2 and resumed == []
    assert (await events())[0]["result"] == "rebooked"
    assert (await db.get_application(app_id))["stage"] == "interview_booked"


async def test_other_triggers_are_ignored(client, secret, app_id, resumed):
    event = json.loads(body_of("booking_created.json", app_id))
    event["triggerEvent"] = "MEETING_ENDED"
    await send(client, json.dumps(event).encode())
    assert await interviews() == [] and resumed == []
    assert (await events())[0]["result"] == "ignored"


async def test_handling_error_returns_500_and_is_retried(client, secret, app_id, resumed, monkeypatch, caplog):
    await invited(app_id)
    body = body_of("booking_created.json", app_id)
    real = calcom.handle_event

    async def boom(event):
        raise RuntimeError("ani@example.com")
    monkeypatch.setattr(calcom, "handle_event", boom)
    assert (await post(client, body, sign(body))).status_code == 500  # so Cal.com redelivers
    assert (await events())[0]["result"] is None and await interviews() == []
    assert "RuntimeError" in caplog.text and "ani@example.com" not in caplog.text

    monkeypatch.setattr(calcom, "handle_event", real)  # Cal.com redelivers the same body
    await send(client, body)
    assert (await events())[0]["result"] == "booked"
    assert len(await interviews()) == 1 and len(resumed) == 1


async def test_malformed_start_time_is_ignored(client, secret, app_id, resumed):
    await invited(app_id)
    for start in ("next Tuesday", 12345):
        await send(client, body_of("booking_created.json", app_id, startTime=start))
    assert await interviews() == [] and resumed == []
    assert [e["result"] for e in await events()] == ["ignored", "ignored"]


async def test_cron_sweeps_unhandled_events_older_than_five_minutes(
    client, secret, two_app_ids, resumed, sent_reminders, monkeypatch
):
    monkeypatch.setattr(settings, "cron_secret", "cron")
    old_app, new_app = two_app_ids
    for a in two_app_ids:
        await invited(a)
    async with db.pool.connection() as conn:  # the old one is also due a reminder
        await conn.execute("update stage_events set at = now() - interval '3 days' where application_id = %s", (old_app,))
    old = await db.store_calcom_event("a" * 64, "BOOKING_CREATED", json.loads(body_of("booking_created.json", old_app)))
    new = await db.store_calcom_event(
        "b" * 64, "BOOKING_CREATED", json.loads(body_of("booking_created.json", new_app, uid="bk-later-333"))
    )
    async with db.pool.connection() as conn:
        for event_id, minutes in ((old, 6), (new, 4)):
            await conn.execute(
                "update calcom_events set received_at = now() - make_interval(mins => %s) where id = %s", (minutes, event_id)
            )
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.status_code == 200
    assert {str(e["id"]): e["result"] for e in await events()} == {old: "booked", new: None}
    assert [str(i["application_id"]) for i in await interviews()] == [old_app]
    assert resumed == [(old_app, "booked", None)]
    assert sent_reminders == []  # booked by the sweep, even though its stage move is still running


async def test_handled_duplicate_is_not_handled_again(client, secret, app_id, resumed):
    await invited(app_id)
    body = body_of("booking_created.json", app_id)
    await send(client, body)
    assert await send(client, body) == {"status": "duplicate", "event_id": None}
    assert len(resumed) == 1


@pytest.mark.parametrize(
    "location, video_call_url, expected",
    [
        # Cal.com's own location wins: metadata can come from a metadata[videoCallUrl] query param.
        ("https://meet.google.com/abc", "https://evil.example/x", "https://meet.google.com/abc"),
        ("integrations:daily", "https://app.cal.com/video/abc", "https://app.cal.com/video/abc"),
        ("javascript:alert(1)", "http://app.cal.com/video/abc", None),
        (None, "javascript:alert(1)", None),
    ],
)
def test_meeting_url_is_https_only(location, video_call_url, expected):
    assert calcom._meeting_url({"location": location, "metadata": {"videoCallUrl": video_call_url}}) == expected


def test_when_is_wib_without_leading_zero():
    assert calcom.format_when(datetime(2026, 12, 5, 7, 30, tzinfo=timezone.utc)) == "Sab 5 Des, 14.30"


async def test_staff_email_is_one_send_to_all_hr(db_pool, monkeypatch, hr_user, ceo_user):
    from app import email
    sent = []

    async def fake(to, subject, body, **_):
        sent.append((sorted(to), subject, body))
    monkeypatch.setattr(email, "send_email", fake)
    await email.send_staff_email("s", "b")
    [(to, subject, body)] = sent
    assert to == sorted(await db.staff_emails()) and (subject, body) == ("s", "b")
    async with db.pool.connection() as conn:
        cur = await conn.execute("select p.role from auth.users u join profiles p on p.id = u.id where u.email = any(%s)", (to,))
        assert {r["role"] for r in await cur.fetchall()} == {"hr"}  # the CEO is not in the hiring flow


def test_booking_link_leaves_out_a_missing_email():
    from app import calcom
    link = calcom.booking_link("https://cal.com/hr/interview", "app-1", "Budi", None)
    assert "email" not in link and "metadata%5Bapplication_id%5D=app-1" in link
