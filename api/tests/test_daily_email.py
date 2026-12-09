"""The 07:00 morning email: composed from the run, the attention report, the cards and the reminders."""
import base64
from datetime import date

import pytest

from app import db, email
from app.agent import email as daily_email
from app.config import settings
from app.reports import render
from tests.test_chat_actions import _stale_invite

DAY = date(2026, 12, 7)
SECRET = "s3cret"


@pytest.fixture
def sent(monkeypatch):
    calls = []

    async def fake(to, subject, body, attachments=None, **_):
        calls.append({"to": to, "subject": subject, "body": body, "attachments": attachments})
    monkeypatch.setattr(daily_email, "send_email", fake)
    return calls


async def _run(status="done", summary="1 candidate has not booked."):
    async with db.pool.connection() as conn:
        await conn.execute("insert into agent_runs (run_date, status, summary) values (%s, %s, %s)", (DAY, status, summary))


async def _card(status="pending"):
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into pending_actions (agent_run_date, kind, summary, payload, status) "
            "values (%s, 'resend_invite', 'Chase 1 candidate', '{}', %s)",
            (DAY, status),
        )


async def test_email_has_summary_waiting_cards_reminders_and_pdf(app_id, hr_user, sent, monkeypatch):
    monkeypatch.setattr(settings, "web_origin", "https://hr.example.com")
    await _stale_invite(app_id, hr_user.id)  # invited 3 days ago: not booked
    async with db.pool.connection() as conn:
        await conn.execute("insert into reminders (application_id, stage) values (%s, 'interview_invited')", (app_id,))
    await _run()
    await _card()
    await _card("done")  # a decided card no longer waits
    assert await daily_email.send_daily(DAY) == {"status": "sent", "recipients": len(sent[0]["to"])}
    [mail] = sent
    assert mail["to"] and all("@" in a for a in mail["to"])
    assert mail["subject"] == "Pagi ini: 2 hal menunggu keputusan Anda (7 Des 2026)"  # 1 not booked + 1 pending card
    body = mail["body"]
    order = [
        "Saran AI\n1 candidate has not booked.",
        "Perlu keputusan Anda\nFinance Manager\n  Belum memesan jadwal: Ani (3 hari)",
        "Kartu dari kerja pagi menunggu persetujuan Anda: 1. Buka https://hr.example.com/",
        "Pengingat terkirim sejak kemarin\n  Ani, Finance Manager",
        "Catatan checklist",
    ]
    positions = [body.index(s) for s in order]
    assert positions == sorted(positions)
    [att] = mail["attachments"]
    assert att["filename"].startswith("Perlu perhatian, 20") and att["filename"].endswith(".pdf")
    assert att["content"][:5] == b"%PDF-"
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select * from daily_emails where run_date = %s", (DAY,))).fetchone()
    assert row["status"] == "sent" and row["recipients"] == len(mail["to"]) and row["finished_at"]


@pytest.mark.parametrize(
    "run, line",
    [
        (None, "Kerja pagi belum berjalan hari ini."),
        ("failed", "Kerja pagi tadi tidak selesai. Angka di bawah tetap terbaru."),
        ("running", "Kerja pagi tadi tidak selesai. Angka di bawah tetap terbaru."),
    ],
)
async def test_email_without_a_finished_run(db_pool, run, line):
    if run:
        await _run(run, None)
    _, body, _ = await daily_email.compose(DAY)
    assert body.startswith(line) and "Saran AI" not in body


async def test_quiet_day(db_pool):
    await _run(summary="No open jobs today.")
    subject, body, _ = await daily_email.compose(DAY)
    assert subject == "Pagi ini: tidak ada yang menunggu Anda (7 Des 2026)"
    assert "Waiting for your approval" not in body and "No open jobs today." in body


async def test_email_sent_once_per_day(db_pool, hr_user, sent):
    assert (await daily_email.send_daily(DAY))["status"] == "sent"
    assert await daily_email.send_daily(DAY) == {"status": "skipped"}
    assert len(sent) == 1


async def test_send_failure_is_stored_and_502(client, hr_user, monkeypatch):
    async def refuse(*a, **kw):
        raise email.EmailError("The example.com domain is not allowed.")
    monkeypatch.setattr(daily_email, "send_email", refuse)
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    monkeypatch.setattr("app.main.daily.wib_today", lambda: DAY)
    assert (await client.post("/cron/daily-email")).status_code == 401
    r = await client.post("/cron/daily-email", headers={"X-Cron-Secret": SECRET})
    assert r.status_code == 502
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select * from daily_emails where run_date = %s", (DAY,))).fetchone()
    assert row["status"] == "failed" and row["error"] == "The example.com domain is not allowed." and row["recipients"] == 0


async def test_cron_route_returns_the_result(client, hr_user, sent, monkeypatch):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    monkeypatch.setattr("app.main.daily.wib_today", lambda: DAY)
    r = await client.post("/cron/daily-email", headers={"X-Cron-Secret": SECRET})
    assert r.status_code == 200 and r.json()["status"] == "sent"


async def test_attachments_reach_resend(monkeypatch):
    calls = []
    monkeypatch.setattr(email.settings, "resend_api_key", "key")
    monkeypatch.setattr(email.settings, "email_redirect_to", "")
    monkeypatch.setattr(email.resend.Emails, "send", lambda params: calls.append(params))
    await email.send_email(["a@example.com"], "Subj", "Body", attachments=[{"filename": "r.pdf", "content": b"%PDF-1"}])
    [params] = calls
    assert params["attachments"] == [{"filename": "r.pdf", "content": base64.b64encode(b"%PDF-1").decode()}]
    await email.send_email(["a@example.com"], "Subj", "Body")
    assert "attachments" not in calls[1]


async def test_monday_email_lists_the_weekends_reminders(app_id, hr_user, sent):
    # the last sent email started 3 days ago (Friday); a reminder went out 2 days ago (Saturday), another before it
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into daily_emails (run_date, status, started_at) values (%s, 'sent', now() - interval '3 days')", (date(2026, 12, 4),)
        )
        await conn.execute(
            "insert into reminders (application_id, stage, sent_at) values (%s, 'interview_invited', now() - interval '2 days')", (app_id,)
        )
    _, body, _ = await daily_email.compose(DAY)
    assert "Pengingat terkirim sejak kemarin\n  cv.pdf, Finance Manager" in body


async def test_reminders_before_the_last_sent_email_are_not_repeated(app_id, hr_user, sent):
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into daily_emails (run_date, status, started_at) values (%s, 'sent', now() - interval '3 hours')", (date(2026, 12, 4),)
        )
        await conn.execute(
            "insert into reminders (application_id, stage, sent_at) values (%s, 'interview_invited', now() - interval '5 hours')", (app_id,)
        )
    _, body, _ = await daily_email.compose(DAY)
    assert "Pengingat terkirim sejak kemarin\nTidak ada." in body
