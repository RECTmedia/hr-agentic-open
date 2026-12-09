from datetime import datetime, timedelta, timezone

import pytest

from app import db, main
from app.config import settings
from app.pipeline import runner
from tests.conftest import stage_path

ANSWER = {"interest": True, "salary_min": 5_000_000, "salary_max": 6_000_000, "domicile": "Bekasi Timur",
          "start_date_text": "Senin, 7 Desember 2026", "availability": ["Pagi"]}


async def _asked(app_id: str, sent_confirmations, by: str | None = None) -> str:
    """Screened, then HR asks the candidate to confirm; returns the link's token."""
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", by)
    return sent_confirmations[-1][1].rsplit("/", 1)[1]


async def _job_details(app_id: str, **cols) -> None:
    sets = ", ".join(f"{c} = %s" for c in cols)
    async with db.pool.connection() as conn:
        await conn.execute(f"update jobs set {sets} where id = (select job_id from applications where id = %s)", (*cols.values(), app_id))


async def test_form_shows_the_job_and_hides_pay_by_default(client, app_id, sent_confirmations, monkeypatch):
    monkeypatch.setattr(settings, "company_name", "PT Contoh")
    token = await _asked(app_id, sent_confirmations)
    await _job_details(app_id, location="Bekasi", work_schedule="Senin-Sabtu", salary_min=4_500_000, salary_max=5_500_000)
    assert sent_confirmations[0][0] == "a@example.com" and sent_confirmations[0][1] == f"{settings.web_origin}/konfirmasi/{token}"
    r = await client.get(f"/confirm/{token}")
    assert r.status_code == 200
    assert r.json() == {"status": "open", "first_name": "Ani", "company": "PT Contoh", "job_title": "Finance Manager",
                        "location": "Bekasi", "work_schedule": "Senin-Sabtu", "salary": None, "answers": None}
    await _job_details(app_id, show_salary=True)
    assert (await client.get(f"/confirm/{token}")).json()["salary"] == {"min": 4_500_000, "max": 5_500_000}
    assert (await db.get_application(app_id))["contact_state"] == "sent"


async def test_first_answer_moves_on_and_code_marks_conflicts(client, app_id, sent_confirmations):
    token = await _asked(app_id, sent_confirmations)
    await _job_details(app_id, location="Cikarang", salary_max=5_500_000)
    r = await client.post(f"/confirm/{token}", json=ANSWER)
    assert r.status_code == 200 and r.json() == {"status": "answered"}
    assert await runner.paused_step(app_id) == "hr_approve"
    a = await db.get_application(app_id)
    assert a["stage"] == "confirming" and a["contact_state"] == "answered"
    async with db.pool.connection() as conn:
        c = await (await conn.execute("select * from confirmations where application_id = %s", (app_id,))).fetchone()
    assert c["conflicts"] == ["domicile_differs"] and c["salary_kind"] == "range" and c["salary_min"] == 5_000_000
    # a salary above the job's range is only a label, never a rejection
    r = await client.post(f"/confirm/{token}", json={**ANSWER, "salary_min": 7_000_000, "salary_max": None})
    assert r.status_code == 200 and await runner.paused_step(app_id) == "hr_approve"  # a later answer does not resume
    async with db.pool.connection() as conn:
        c = await (await conn.execute("select * from confirmations where application_id = %s", (app_id,))).fetchone()
    assert set(c["conflicts"]) == {"salary_above_range", "domicile_differs"} and c["salary_kind"] == "exact"
    assert (await client.get(f"/confirm/{token}")).json()["answers"]["salary_min"] == 7_000_000


@pytest.mark.parametrize("first", [True, False])
async def test_not_interested_withdraws(client, app_id, sent_confirmations, first):
    token = await _asked(app_id, sent_confirmations)
    if not first:
        await client.post(f"/confirm/{token}", json=ANSWER)
    r = await client.post(f"/confirm/{token}", json={"interest": False})
    assert r.json() == {"status": "withdrawn"}
    assert (await db.get_application(app_id))["stage"] == "withdrawn"
    assert (await client.get(f"/confirm/{token}")).status_code == 410


async def test_wants_hr_is_its_own_state(client, app_id, sent_confirmations):
    token = await _asked(app_id, sent_confirmations)
    await client.post(f"/confirm/{token}", json={**ANSWER, "wants_hr": True})
    assert (await db.get_application(app_id))["contact_state"] == "wants_hr"


async def test_after_approval_the_form_says_received(client, app_id, hr_user, sent_confirmations):
    token = await _asked(app_id, sent_confirmations, hr_user.id)
    await client.post(f"/confirm/{token}", json=ANSWER)
    await runner.resume(app_id, "approve", hr_user.id)
    assert (await client.get(f"/confirm/{token}")).json()["status"] == "done"
    r = await client.post(f"/confirm/{token}", json=ANSWER)
    assert r.status_code == 409 and r.json()["detail"].startswith("Jawaban Anda sudah diterima")


@pytest.mark.parametrize("body", [{"interest": True}, {**ANSWER, "salary_max": 1}, {**ANSWER, "salary_min": -5}, {**ANSWER, "domicile": " "}])
async def test_incomplete_or_bad_answers_are_refused(client, app_id, sent_confirmations, body):
    token = await _asked(app_id, sent_confirmations)
    assert (await client.post(f"/confirm/{token}", json=body)).status_code == 422
    assert await runner.paused_step(app_id) == "wait_confirmation"


async def test_unknown_or_expired_links_are_gone(client, app_id, sent_confirmations):
    assert (await client.get("/confirm/nope")).status_code == 410
    token = await _asked(app_id, sent_confirmations)
    async with db.pool.connection() as conn:
        await conn.execute("update confirmations set expires_at = now() - interval '1 minute'")
    assert (await client.get(f"/confirm/{token}")).status_code == 410
    assert (await client.post(f"/confirm/{token}", json=ANSWER)).status_code == 410


async def test_ask_again_gives_a_new_link_and_drops_answers(client, app_id, hr_user, sent_confirmations):
    old = await _asked(app_id, sent_confirmations, hr_user.id)
    await client.post(f"/confirm/{old}", json=ANSWER)
    await runner.resume(app_id, "ask_again", hr_user.id)
    new = sent_confirmations[-1][1].rsplit("/", 1)[1]
    assert new != old and (await client.get(f"/confirm/{old}")).status_code == 410
    assert (await client.get(f"/confirm/{new}")).json()["status"] == "open"
    assert await runner.paused_step(app_id) == "wait_confirmation"


@pytest.mark.parametrize("at", ["wait_confirmation", "hr_approve"])
async def test_reject_and_undo_come_back_to_the_same_step(client, app_id, hr_user, sent_confirmations, at):
    token = await _asked(app_id, sent_confirmations, hr_user.id)
    if at == "hr_approve":
        await client.post(f"/confirm/{token}", json=ANSWER)
    await runner.resume(app_id, "reject", hr_user.id)
    await runner.resume(app_id, "undo", hr_user.id)
    assert await runner.paused_step(app_id) == at
    assert (await stage_path(app_id))[-2:] == ["rejected_pending", "confirming"]


async def _sent_ago(app_id: str, days: float) -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "update confirmations set sent_at = %s where application_id = %s",
            (datetime.now(timezone.utc) - timedelta(days=days), app_id),
        )


@pytest.fixture
def any_hour(monkeypatch):
    monkeypatch.setattr(main, "SEND_HOURS", range(24))
    monkeypatch.setattr(settings, "cron_secret", "cron")


async def test_day_two_reminder_has_a_fresh_link_once(client, app_id, sent_confirmations, any_hour, monkeypatch):
    reminders = []

    async def fake(to, name, job_title, location, link):
        reminders.append(link)
    monkeypatch.setattr(main.email, "send_confirmation_reminder", fake)
    old = await _asked(app_id, sent_confirmations)
    await _sent_ago(app_id, 2.1)
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.json() == {"sent": 1, "no_response": 0, "failed": []}
    new = reminders[0].rsplit("/", 1)[1]
    assert (await client.get(f"/confirm/{old}")).status_code == 410 and (await client.get(f"/confirm/{new}")).status_code == 200
    assert (await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})).json()["sent"] == 0  # once


async def test_day_four_marks_no_response_and_a_late_answer_still_counts(client, app_id, sent_confirmations, any_hour):
    token = await _asked(app_id, sent_confirmations)
    await _sent_ago(app_id, 4.1)
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.json()["no_response"] == 1
    assert (await db.get_application(app_id))["contact_state"] == "no_response"
    assert await runner.paused_step(app_id) == "wait_confirmation"
    assert (await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})).json()["no_response"] == 0
    await client.post(f"/confirm/{token}", json=ANSWER)  # late, but welcome
    assert await runner.paused_step(app_id) == "hr_approve"


async def test_reminders_wait_for_sending_hours(client, app_id, sent_confirmations, monkeypatch):
    monkeypatch.setattr(main, "SEND_HOURS", range(0))
    monkeypatch.setattr(settings, "cron_secret", "cron")
    await _asked(app_id, sent_confirmations)
    await _sent_ago(app_id, 2.1)
    assert (await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})).json()["sent"] == 0


async def test_a_failed_ask_again_email_keeps_the_answers_and_the_link(client, app_id, hr_user, sent_confirmations, monkeypatch):
    from app import email
    token = await _asked(app_id, sent_confirmations, hr_user.id)
    await client.post(f"/confirm/{token}", json=ANSWER)

    async def down(*args):
        raise email.EmailError("Email service down")
    monkeypatch.setattr(email, "send_confirmation_request", down)
    state = await runner.resume(app_id, "ask_again", hr_user.id)
    assert state["invite_error"] == "Email service down"
    assert await runner.paused_step(app_id) == "hr_approve"
    form = (await client.get(f"/confirm/{token}")).json()  # the old link still works, answers intact
    assert form["status"] == "answered" and form["answers"]["salary_min"] == 5_000_000
    await runner.resume(app_id, "resend", hr_user.id)  # resend is allowed here too; still failing, still nothing lost
    assert (await client.get(f"/confirm/{token}")).json()["status"] == "answered"


async def test_a_failed_reminder_keeps_the_old_link(client, app_id, sent_confirmations, any_hour, monkeypatch):
    async def down(*args):
        raise RuntimeError("Resend down")
    monkeypatch.setattr(main.email, "send_confirmation_reminder", down)
    token = await _asked(app_id, sent_confirmations)
    await _sent_ago(app_id, 2.1)
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.json() == {"sent": 0, "no_response": 0, "failed": [app_id]}
    assert (await client.get(f"/confirm/{token}")).status_code == 200


@pytest.mark.parametrize(("text", "ok"), [
    ("bulan depan", False), ("Minggu depan", False), ("besok", False), ("next month", False),
    ("Januari 2027", True), ("segera", True), ("1 Februari 2027", True), ("Senin depan, 7 Desember 2026", True),
])
def test_start_date_must_not_be_relative(text, ok):
    """Relative words ("bulan depan") mean nothing on HR's card a week later: a month and year is asked for."""
    from pydantic import ValidationError
    from app.confirm import AnswerIn
    body = {**ANSWER, "start_date_text": text}
    if ok:
        assert AnswerIn(**body).start_date_text == text
    else:
        with pytest.raises(ValidationError):
            AnswerIn(**body)
