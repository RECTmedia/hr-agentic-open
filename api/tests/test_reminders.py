from urllib.parse import parse_qs, urlsplit

from app import db, email
from app.config import settings
from app.pipeline import runner
from tests.conftest import _screen, to_invited

SECRET = "cron-secret"


async def _run(client, secret: str | None = SECRET):
    return await client.post("/cron/reminders", headers={"X-Cron-Secret": secret} if secret is not None else {})


async def _invited(app_id: str) -> None:
    await runner.run_screening(app_id)
    await to_invited(app_id)


async def _backdate(app_id: str, minutes: int) -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "update stage_events set at = now() - make_interval(mins => %s) where application_id = %s",
            (minutes, app_id),
        )


async def _reminder_rows(app_id: str) -> int:
    async with db.pool.connection() as conn:
        cur = await conn.execute("select count(*) as n from reminders where application_id = %s", (app_id,))
        return (await cur.fetchone())["n"]


async def test_cron_needs_the_secret(client, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", "")
    assert (await _run(client)).status_code == 503
    assert (await _run(client, "")).status_code == 503
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    assert (await _run(client, None)).status_code == 401
    assert (await _run(client, "wrong")).status_code == 401
    r = await client.post("/cron/reminders", headers=[(b"x-cron-secret", "wrong-é".encode("latin-1"))])
    assert r.status_code == 401  # non-ASCII must not crash the comparison
    assert sent_reminders == []


async def test_reminder_after_two_days(client, app_id, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    await _invited(app_id)
    await _backdate(app_id, 2 * 24 * 60 + 1)
    r = await _run(client)
    assert r.status_code == 200 and r.json() == {"sent": 1, "no_response": 0, "failed": []}
    [(to, name, title, link)] = sent_reminders
    query = parse_qs(urlsplit(link).query)
    assert to == "a@example.com" and name == "Ani" and title == "Finance Manager"
    assert link.startswith("https://cal.com/ceo+hr?") and query["metadata[application_id]"] == [app_id]
    assert email.REMINDER_SUBJECT.format(job_title=title).startswith("Pengingat")
    assert await _reminder_rows(app_id) == 1
    assert (await db.get_application(app_id))["stage"] == "interview_invited"


async def test_no_reminder_before_two_days(client, app_id, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    await _invited(app_id)
    await _backdate(app_id, 2 * 24 * 60 - 5)
    assert (await _run(client)).json() == {"sent": 0, "no_response": 0, "failed": []}
    assert sent_reminders == [] and await _reminder_rows(app_id) == 0


async def test_reminder_sent_once_and_never_after_booking(client, app_id, two_app_ids, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    booked = two_app_ids[0]
    await _invited(app_id)
    await _invited(booked)
    await runner.resume(booked, "booked", None)
    for a in (app_id, booked):
        await _backdate(a, 3 * 24 * 60)
    assert (await _run(client)).json() == {"sent": 1, "no_response": 0, "failed": []}
    assert (await _run(client)).json() == {"sent": 0, "no_response": 0, "failed": []}
    assert len(sent_reminders) == 1 and await _reminder_rows(booked) == 0


async def test_failed_send_releases_the_claim(client, app_id, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    await _invited(app_id)
    await _backdate(app_id, 3 * 24 * 60)

    failures = [RuntimeError("Resend 429")]

    async def flaky(to, name, job_title, slots, link=None):
        if failures:
            raise failures.pop()
        sent_reminders.append((to, name, job_title, link))
    monkeypatch.setattr(email, "send_interview_reminder", flaky)
    assert (await _run(client)).json() == {"sent": 0, "no_response": 0, "failed": [app_id]}
    assert await _reminder_rows(app_id) == 0

    assert (await _run(client)).json() == {"sent": 1, "no_response": 0, "failed": []}
    assert await _reminder_rows(app_id) == 1


async def test_no_reminder_when_booked_after_the_due_query(client, app_id, monkeypatch, sent_reminders):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    await _invited(app_id)
    await _backdate(app_id, 3 * 24 * 60)
    real = db.due_invite_reminders

    async def due_then_booked(older_than):
        due = await real(older_than)
        await runner.resume(app_id, "booked", None)  # the webhook lands after the query, before the send
        return due
    monkeypatch.setattr(db, "due_invite_reminders", due_then_booked)
    assert (await _run(client)).json() == {"sent": 0, "no_response": 0, "failed": []}
    assert sent_reminders == [] and await _reminder_rows(app_id) == 0


async def test_reminder_without_an_extracted_name_skips_the_file_name(
    client, app_id, monkeypatch, screen_sequence
):
    monkeypatch.setattr(settings, "cron_secret", SECRET)
    nameless = _screen()
    nameless.screen.contact.name = None
    screen_sequence(nameless)
    await _invited(app_id)
    await _backdate(app_id, 3 * 24 * 60)
    sent = []

    async def fake_send(to, subject, body):
        sent.append(body)
    monkeypatch.setattr(email, "send_email", fake_send)
    assert (await _run(client)).json() == {"sent": 1, "no_response": 0, "failed": []}
    [body] = sent
    assert body.startswith("Halo,\n")
    link = __import__("re").search(r"https://\S+", body).group(0)  # "Pilih jadwal lain melalui tautan ini: <link>"
    assert "name" not in parse_qs(urlsplit(link).query)
