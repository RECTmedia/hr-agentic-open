from urllib.parse import parse_qs, urlsplit

import pytest

from app import db, email
from app.pipeline import runner
from tests.conftest import legacy_shortlisted, stage_path, to_invited


async def _act(client, app_id: str, action: str):
    return await client.post(f"/applications/{app_id}/actions", json={"action": action})


async def _invited(app_id: str, by: str | None = None) -> None:
    await runner.run_screening(app_id)
    await to_invited(app_id, by)


async def _at_decision(app_id: str) -> None:
    await _invited(app_id)
    await runner.resume(app_id, "booked", None)


async def _by_user(app_id: str, to_stage: str) -> str | None:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select by_user::text from stage_events where application_id = %s and to_stage = %s order by id desc",
            (app_id, to_stage),
        )
        return (await cur.fetchone())["by_user"]


async def test_confirm_then_approve_then_invite(client, app_id, as_user, hr_user, sent_invites):
    as_user(hr_user)
    await runner.run_screening(app_id)
    assert (await _act(client, app_id, "shortlist")).status_code == 200  # "Minta konfirmasi kandidat"
    assert (await db.get_application(app_id))["stage"] == "confirming" and sent_invites == []  # no Cal.com link yet
    await runner.resume(app_id, "answered", None)  # the candidate's form
    # "Sahkan & kirim undangan": since 5 Dec 2026 approving always sends the invite in the same click
    assert (await _act(client, app_id, "approve")).status_code == 200
    approved = await db.get_application(app_id)
    assert str(approved["ready_by"]) == hr_user.id and approved["ready_at"]
    assert await _by_user(app_id, "shortlisted") == hr_user.id
    assert (await stage_path(app_id))[-4:] == ["needs_review", "confirming", "shortlisted", "interview_invited"]
    [(to, link)] = sent_invites
    query = parse_qs(urlsplit(link).query)
    assert to == "a@example.com"
    assert query["metadata[application_id]"] == [app_id] and query["name"] == ["Ani"]
    assert await runner.paused_step(app_id) == "wait_interview_booked"


async def test_an_invite_needs_slots_not_a_link(client, app_id, as_user, hr_user, sent_invites):
    """Since 5 Dec 2026 the invite lists the job's slots; a Cal.com link is only a second way to book."""
    as_user(hr_user)
    await runner.run_screening(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set interview_link = null")
    assert (await _act(client, app_id, "shortlist")).status_code == 200
    await runner.resume(app_id, "answered", None)
    assert (await _act(client, app_id, "approve")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert sent_invites == [("a@example.com", None)]


async def test_resend_sends_again_and_stays_invited(client, app_id, as_user, hr_user, sent_invites):
    as_user(hr_user)
    await _invited(app_id)
    r = await _act(client, app_id, "resend")
    assert r.status_code == 200
    assert len(sent_invites) == 2
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert (await stage_path(app_id)).count("interview_invited") == 1
    assert await runner.allowed_actions(app_id) == ["resend", "reject", "booked"]


async def test_reject_while_invited_then_undo_returns_to_invited(client, app_id, as_user, hr_user):
    as_user(hr_user)
    await _invited(app_id)
    assert (await _act(client, app_id, "reject")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert (await _act(client, app_id, "undo")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert await runner.paused_step(app_id) == "wait_interview_booked"


async def test_wait_next_stage_can_invite(client, app_id, as_user, hr_user, sent_invites):
    # A run paused at wait_next_stage by the current code, as after Reject then Undo; a checkpoint paused there
    # before Phase 2 keeps its stored ["reject"] until then.
    as_user(hr_user)
    await legacy_shortlisted(app_id)
    assert await runner.allowed_actions(app_id) == ["reject", "invite"]
    r = await _act(client, app_id, "invite")
    assert r.status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert len(sent_invites) == 1
    assert await runner.paused_step(app_id) == "wait_interview_booked"


async def test_booked_moves_to_booked_and_waits_for_the_decision(client, app_id, as_user, hr_user):
    as_user(hr_user)
    await _invited(app_id)
    assert (await _act(client, app_id, "booked")).status_code == 422  # only the webhook books
    await runner.resume(app_id, "booked", None)
    assert (await db.get_application(app_id))["stage"] == "interview_booked"
    assert await _by_user(app_id, "interview_booked") is None
    assert await runner.paused_step(app_id) == "interview_decision"
    assert await runner.allowed_actions(app_id) == ["offer", "reject", "resend"]


async def test_hr_decides_and_the_ceo_cannot(client, hr_user, ceo_user, as_user, app_id):
    await runner.run_screening(app_id)
    as_user(ceo_user)
    r = await _act(client, app_id, "reject")  # at hr_shortlist
    assert r.status_code == 403 and r.json() == {"detail": "Khusus HR"}
    await to_invited(app_id, hr_user.id)
    await runner.resume(app_id, "booked", None)
    for action in ("offer", "reject"):  # the CEO is not in the hiring flow
        r = await _act(client, app_id, action)
        assert r.status_code == 403 and r.json() == {"detail": "Khusus HR"}
    as_user(hr_user)
    assert (await _act(client, app_id, "offer")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "offer"
    assert await _by_user(app_id, "offer") == hr_user.id
    assert await runner.paused_step(app_id) == "wait_offer_stage"
    assert await runner.allowed_actions(app_id) == ["reject"]


async def test_resend_at_decision_needs_a_cancelled_interview(client, app_id, as_user, hr_user, sent_invites):
    as_user(hr_user)
    await _at_decision(app_id)
    r = await _act(client, app_id, "resend")  # no interview row yet
    assert r.status_code == 409 and r.json() == {"detail": "Wawancara ini tidak dibatalkan"}
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into interviews (application_id, calcom_uid, start_at) values (%s, 'uid-1', now())", (app_id,)
        )
    r = await _act(client, app_id, "resend")
    assert r.status_code == 409 and r.json() == {"detail": "Wawancara ini tidak dibatalkan"}
    async with db.pool.connection() as conn:
        await conn.execute("update interviews set status = 'cancelled'")
    assert (await _act(client, app_id, "resend")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert len(sent_invites) == 2
    assert await runner.paused_step(app_id) == "wait_interview_booked"


async def test_reject_at_decision_goes_to_to_notify_and_undo_returns_to_decision(client, hr_user, as_user, app_id):
    await _at_decision(app_id)
    as_user(hr_user)
    assert (await _act(client, app_id, "reject")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert await _by_user(app_id, "rejected_pending") == hr_user.id
    assert await runner.allowed_actions(app_id) == ["undo", "notify"]
    assert (await _act(client, app_id, "undo")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_booked"
    assert await runner.paused_step(app_id) == "interview_decision"


async def test_hr_rejects_at_offer_and_undo_returns_to_offer(client, app_id, as_user, hr_user):
    as_user(hr_user)
    await _at_decision(app_id)
    await runner.resume(app_id, "offer", None)
    assert (await _act(client, app_id, "reject")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert (await _act(client, app_id, "undo")).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "offer"
    assert await runner.paused_step(app_id) == "wait_offer_stage"


def _stale_first_read(monkeypatch, seen: str | None) -> None:
    """act()'s role check reads `seen`; later reads see the real step, as when the run moves before the lock."""
    real, reads = runner.paused_step, []

    async def stale(application_id):
        reads.append(application_id)
        return seen if len(reads) == 1 else await real(application_id)
    monkeypatch.setattr(runner, "paused_step", stale)


# seen=None: the booking was mid-flight (no interrupt in the checkpoint) when act() looked.
# seen="wait_interview_booked": the booking landed after act() looked; this also fails if act() drops the step.
@pytest.mark.parametrize("seen", [None, "wait_interview_booked"])
async def test_reject_is_refused_if_the_step_changed_mid_click(client, app_id, as_user, hr_user, monkeypatch, seen):
    as_user(hr_user)
    await _at_decision(app_id)
    _stale_first_read(monkeypatch, seen)
    r = await _act(client, app_id, "reject")
    assert r.status_code == 409 and r.json() == {"detail": "Status kandidat sudah berubah. Muat ulang halaman."}
    assert (await db.get_application(app_id))["stage"] == "interview_booked"
    assert await runner.paused_step(app_id) == "interview_decision"


async def test_hr_resend_reaching_the_decision_mid_click_is_409(
    client, app_id, as_user, hr_user, sent_invites, monkeypatch
):
    as_user(hr_user)
    await _at_decision(app_id)
    _stale_first_read(monkeypatch, None)  # so the cancelled-interview pre-check did not run
    r = await _act(client, app_id, "resend")
    assert r.status_code == 409 and r.json() == {"detail": "Status kandidat sudah berubah. Muat ulang halaman."}
    assert len(sent_invites) == 1 and (await db.get_application(app_id))["stage"] == "interview_booked"


async def test_hr_reject_on_a_failed_booking_retries_it_then_409(client, app_id, as_user, hr_user, monkeypatch):
    as_user(hr_user)
    await _invited(app_id)
    real = db.set_stage

    async def down(application_id, to_stage, by_user=None):
        if to_stage == "interview_booked":
            raise RuntimeError("db down")
        await real(application_id, to_stage, by_user)
    monkeypatch.setattr(db, "set_stage", down)
    with pytest.raises(RuntimeError):
        await runner.resume(app_id, "booked", None)
    monkeypatch.setattr(db, "set_stage", real)
    assert await runner.paused_step(app_id) is None  # failed in interview_booked
    r = await _act(client, app_id, "reject")  # retries the booking, which reaches the decision step
    assert r.status_code == 409 and r.json() == {"detail": "Status kandidat sudah berubah. Muat ulang halaman."}
    assert (await db.get_application(app_id))["stage"] == "interview_booked"
    assert await runner.paused_step(app_id) == "interview_decision"


@pytest.fixture
def invite_fails(monkeypatch, sent_invites):
    """Invites fail while fail[0] is True; after that they reach the sent_invites recorder."""
    recorder, fail = email.send_interview_invite, [True]

    async def maybe(to, name, job_title, slots, link=None):
        if fail[0]:
            raise email.EmailError("The example.com domain is not allowed.")
        await recorder(to, name, job_title, slots, link)
    monkeypatch.setattr(email, "send_interview_invite", maybe)
    return fail


async def test_failed_confirmation_email_changes_nothing(client, app_id, as_user, hr_user, monkeypatch):
    fail = [True]

    async def maybe(*args):
        if fail[0]:
            raise email.EmailError("The example.com domain is not allowed.")
    monkeypatch.setattr(email, "send_confirmation_request", maybe)
    as_user(hr_user)
    await runner.run_screening(app_id)
    r = await _act(client, app_id, "shortlist")
    # the provider's reason goes to the log, not to HR
    assert r.status_code == 502 and r.json()["detail"] == "Form konfirmasi gagal terkirim (email/WA), jadi tidak ada yang berubah. Coba lagi."
    assert (await stage_path(app_id))[-1] == "needs_review" and await runner.paused_step(app_id) == "hr_shortlist"
    fail[0] = False  # e.g. HR fixed the address
    assert (await _act(client, app_id, "shortlist")).status_code == 200
    assert (await stage_path(app_id))[-1] == "confirming" and await runner.paused_step(app_id) == "wait_confirmation"


async def test_failed_invite_from_wait_next_stage_stays_shortlisted(client, app_id, as_user, hr_user, invite_fails):
    as_user(hr_user)
    await legacy_shortlisted(app_id)
    assert (await _act(client, app_id, "invite")).status_code == 502
    assert (await db.get_application(app_id))["stage"] == "shortlisted"
    assert await runner.allowed_actions(app_id) == ["reject", "invite"]


async def test_failed_resend_keeps_waiting(client, app_id, as_user, hr_user, invite_fails):
    as_user(hr_user)
    invite_fails[0] = False
    await _invited(app_id)
    invite_fails[0] = True
    assert (await _act(client, app_id, "resend")).status_code == 502
    assert (await db.get_application(app_id))["stage"] == "interview_invited"
    assert await runner.paused_step(app_id) == "wait_interview_booked"
    assert (await _act(client, app_id, "reject")).status_code == 200  # the earlier failure does not stick
