from datetime import datetime, timedelta, timezone

import pytest

from app import confirm_token, db, fit, main
from app.config import settings
from app.pipeline import runner
from tests.conftest import stage_path

ANSWER = {"interest": True, "salary_min": 5_000_000, "salary_max": None, "domicile": "Bekasi", "start_date_text": "Segera"}
JOB = {"salary_max": 5_500_000, "location": "Bekasi", "interview_link": "https://cal.com/hr"}
FIT_ANSWER = {"interest": True, "salary_min": 5_000_000, "salary_kind": "exact", "conflicts": [], "wants_hr": False}


@pytest.mark.parametrize(("lane", "answer", "job", "expected"), [
    ("rekomendasi_kuat", FIT_ANSWER, JOB, []),
    ("perlu_dicek", FIT_ANSWER, JOB, ["lane"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "interest": None}, JOB, ["interest"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "salary_kind": "negotiable"}, JOB, ["salary_unclear"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "salary_min": None}, JOB, ["salary_unclear"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "salary_min": 6_000_000}, JOB, ["salary_above_range"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "salary_min": 6_000_000, "conflicts": ["salary_above_range"]}, JOB, ["salary_above_range"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "conflicts": ["domicile_differs"]}, JOB, ["conflicts"]),
    ("rekomendasi_kuat", {**FIT_ANSWER, "wants_hr": True}, JOB, ["wants_hr"]),
    ("rekomendasi_kuat", FIT_ANSWER, {**JOB, "salary_max": None}, ["job_salary"]),
    ("rekomendasi_kuat", FIT_ANSWER, {**JOB, "location": " "}, ["job_location"]),
    ("rekomendasi_kuat", FIT_ANSWER, {**JOB, "interview_link": None}, []),  # slots, not a link, since 5 Dec 2026
    ("rekomendasi_kuat", None, JOB, ["interest", "salary_unclear"]),
])
def test_fit_needs_every_condition(lane, answer, job, expected):
    assert fit.missed(lane, answer, job) == expected


async def _job(app_id: str, auto: bool = True) -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "update jobs set auto_advance = %s, salary_max = 5500000, location = 'Bekasi' "
            "where id = (select job_id from applications where id = %s)", (auto, app_id),
        )


@pytest.fixture
def daytime(monkeypatch):
    monkeypatch.setattr(confirm_token, "SEND_HOURS", range(24))
    monkeypatch.setattr(main, "SEND_HOURS", range(24))


async def test_off_behaves_as_before(app_id, daytime, sent_confirmations):
    await _job(app_id, auto=False)
    await runner.run_screening(app_id)
    assert await runner.paused_step(app_id) == "hr_shortlist" and sent_confirmations == []


async def test_on_contacts_a_strong_match_without_hr(app_id, daytime, sent_confirmations):
    await _job(app_id)
    await runner.run_screening(app_id)  # the fixture screen is lane rekomendasi_kuat
    assert await runner.paused_step(app_id) == "wait_confirmation"
    assert len(sent_confirmations) == 1 and (await db.get_application(app_id))["contact_state"] == "sent"
    async with db.pool.connection() as conn:
        by = await (await conn.execute(
            "select by_user from stage_events where application_id = %s and to_stage = 'confirming'", (app_id,))).fetchone()
    assert by["by_user"] is None  # the agent, not a person


async def test_on_leaves_other_lanes_to_hr(app_id, daytime, sent_confirmations, screen_sequence):
    from tests.conftest import _screen
    weak = _screen()
    weak.screen.results[0].status = "partly"
    screen_sequence(weak)
    await _job(app_id)
    await runner.run_screening(app_id)
    assert await runner.paused_step(app_id) == "hr_shortlist" and sent_confirmations == []


async def test_outside_sending_hours_it_waits_for_the_morning(client, app_id, sent_confirmations, monkeypatch):
    monkeypatch.setattr(confirm_token, "SEND_HOURS", range(0))
    await _job(app_id)
    await runner.run_screening(app_id)
    assert await runner.paused_step(app_id) == "wait_confirmation" and sent_confirmations == []
    assert (await db.get_application(app_id))["stage"] == "confirming"
    async with db.pool.connection() as conn:
        await conn.execute("update confirmations set send_after = now() - interval '1 minute'")
    monkeypatch.setattr(main, "SEND_HOURS", range(24))
    monkeypatch.setattr(settings, "cron_secret", "cron")
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.json()["sent"] == 1 and len(sent_confirmations) == 1
    assert (await db.get_application(app_id))["contact_state"] == "sent"
    assert (await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})).json()["sent"] == 0


async def _answered(client, app_id: str, sent_confirmations, **answer) -> None:
    token = sent_confirmations[-1][1].rsplit("/", 1)[1]
    assert (await client.post(f"/confirm/{token}", json={**ANSWER, **answer})).status_code == 200


async def test_a_fit_candidate_is_approved_and_invited_without_hr(client, app_id, daytime, sent_confirmations, sent_invites):
    """Fit 100% needs no HR click."""
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations)
    assert (await stage_path(app_id))[-3:] == ["confirming", "shortlisted", "interview_invited"]
    a = await db.get_application(app_id)
    assert len(sent_invites) == 1 and a["ready_by"] is None and a["decision_note"].startswith("Disahkan otomatis: Cocok 100%")
    assert await runner.paused_step(app_id) == "wait_interview_booked"


async def test_a_guardrail_leaves_it_to_hr_and_hrs_approval_invites(client, app_id, hr_user, as_user, daytime, sent_confirmations, sent_invites):
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations, salary_min=7_000_000)  # above the range: code says HR
    a = await db.get_application(app_id)
    assert await runner.paused_step(app_id) == "hr_approve" and sent_invites == []
    assert a["decision_note"] == "Perlu keputusan HR: Ekspektasi gaji di atas rentang lowongan"
    as_user(hr_user)  # HR's approval always sends the invite now, whatever the button said
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "approve"})).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "interview_invited" and len(sent_invites) == 1


async def test_a_failed_invite_keeps_siap_wawancara(client, app_id, hr_user, as_user, daytime, sent_confirmations, monkeypatch):
    from app import email

    async def down(*args):
        raise email.EmailError("Email service down")
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations, salary_min=7_000_000)  # not fit: waits for HR
    monkeypatch.setattr(email, "send_interview_invite", down)
    as_user(hr_user)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "approve_invite"})
    assert r.status_code == 502 and r.json()["detail"].startswith("Sudah disetujui: Siap wawancara")
    assert (await db.get_application(app_id))["stage"] == "shortlisted"
    assert await runner.paused_step(app_id) == "wait_next_stage"  # "Kirim undangan wawancara" tries again


async def test_toggle_is_hr_only(client, app_id, hr_user, ceo_user, as_user):
    job_id = str((await db.get_application(app_id))["job_id"])
    as_user(ceo_user)
    assert (await client.put(f"/jobs/{job_id}/auto-advance", json={"enabled": True})).status_code == 403
    as_user(hr_user)
    assert (await client.put(f"/jobs/{job_id}/auto-advance", json={"enabled": True})).json()["auto_advance"] is True
    assert (await db.get_job(job_id))["auto_advance"] is True


async def test_an_older_pause_without_approve_invite_still_approves_and_invites(
    client, app_id, hr_user, as_user, daytime, sent_confirmations, sent_invites, monkeypatch
):
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations, salary_min=7_000_000)  # not fit: waits for HR
    real = runner.allowed_actions

    async def old_list(application_id):  # legacy paused state at hr_approve without approve_invite
        return [a for a in await real(application_id) if a != "approve_invite"]
    monkeypatch.setattr(runner, "allowed_actions", old_list)
    as_user(hr_user)
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "approve_invite"})).status_code == 200
    assert (await stage_path(app_id))[-2:] == ["shortlisted", "interview_invited"] and len(sent_invites) == 1


async def test_a_queued_send_that_fails_shows_hr_and_is_not_retried(client, app_id, sent_confirmations, monkeypatch):
    from app import email
    monkeypatch.setattr(confirm_token, "SEND_HOURS", range(0))
    await _job(app_id)
    await runner.run_screening(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update confirmations set send_after = now() - interval '1 minute'")

    async def down(*args):
        raise email.EmailError("Recipient rejected")
    monkeypatch.setattr(email, "send_confirmation_request", down)
    monkeypatch.setattr(main, "SEND_HOURS", range(24))
    monkeypatch.setattr(settings, "cron_secret", "cron")
    r = await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})
    assert r.json()["failed"] == [app_id] and (await db.get_application(app_id))["contact_state"] == "unreachable"
    assert (await client.post("/cron/reminders", headers={"X-Cron-Secret": "cron"})).json()["failed"] == []  # once



@pytest.mark.parametrize(("status", "recommendation", "ai_error", "contacted"), [
    ("partly", "maybe", None, True),          # a must-have only partly shown: the answers can settle it
    ("unknown", "shortlist", None, True),     # the CV doesn't say: ask
    ("not_met", "maybe", None, False),        # fails a must-have: never
    ("met", "reject", None, False),           # the AI suggests rejecting: HR looks first
])
async def test_longgar_also_contacts_perlu_dicek(app_id, daytime, sent_confirmations, screen_sequence, status, recommendation, ai_error, contacted):
    from tests.conftest import _screen
    o = _screen()
    o.screen.results[0].status = status
    o.screen.recommendation = recommendation
    screen_sequence(o)
    await _job(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set auto_level = 'longgar' where id = (select job_id from applications where id = %s)", (app_id,))
    await runner.run_screening(app_id)
    assert (await runner.paused_step(app_id) == "wait_confirmation") is contacted
    assert len(sent_confirmations) == (1 if contacted else 0)


def test_an_unreadable_cv_is_never_contacted():
    from app.pipeline.graph import auto_contacts
    assert not auto_contacts({"lane": "perlu_dicek", "auto_level": "longgar", "ai_error": "unreadable", "recommendation": None})


async def test_the_level_is_saved_and_kept(client, as_user, hr_user):
    from tests.conftest import _open_job
    job_id = await _open_job()
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/auto-advance", json={"enabled": True, "level": "longgar"})
    assert r.json() == {"id": job_id, "auto_advance": True, "auto_level": "longgar"}
    r = await client.put(f"/jobs/{job_id}/auto-advance", json={"enabled": False})  # level kept
    assert r.json()["auto_level"] == "longgar"
    assert (await client.put(f"/jobs/{job_id}/auto-advance", json={"enabled": True, "level": "semua"})).status_code == 422


async def test_a_new_job_starts_with_the_automatic_path_on_longgar(db_pool):
    from app.ai.schemas import Checklist, ChecklistItem
    job = await db.create_job("CS", "Excel", "Ramah", Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[]), None)
    assert (job["auto_advance"], job["auto_level"]) == (True, "longgar")  # decision 5 Dec 2026; HR can switch it off


# The overall score and coverage gate Perlu dicek; an inferred must not met always goes to HR first.
CL = {"items": [{"id": "m1", "kind": "must", "text": "Menguasai Excel", "inferred": False},
                {"id": "m2", "kind": "must", "text": "Bisa bahasa Inggris", "inferred": True}], "excluded": []}


def _inputs(lane="perlu_dicek", overall=70, coverage=80, seniority="mid", m2="met", **over):
    ev = {"parts": [{"part": p, "score": 3, "evidence": ["x"], "reason": "r"} for p in
                    ("competency", "experience", "ownership", "leadership", "strategic")]}
    return {"lane": lane, "auto_level": "longgar", "ai_error": None, "recommendation": "maybe", "overall_score": overall,
            "weight_coverage": coverage, "seniority": seniority, "weights": None, "contact_min_score": 60,
            "contact_min_coverage": 60, "checklist": CL,
            "screen": {"results": [{"item_id": "m1", "status": "partly"}, {"item_id": "m2", "status": m2}], "evaluation": ev},
            **over}


@pytest.mark.parametrize(("inputs", "contacted"), [
    (_inputs(), True),
    (_inputs(overall=55), False),
    (_inputs(coverage=50), False),
    (_inputs(overall=None, coverage=0), False),                   # no score at all: HR looks first
    (_inputs(seniority=None, overall=10, coverage=0), True),      # no seniority yet: today's rule
    (_inputs(m2="not_met", overall=90), False),                   # an inferred must not met: HR first
    (_inputs(m2="not_met", seniority=None), False),
    (_inputs(lane="rekomendasi_kuat", overall=10, coverage=10), True),
    (_inputs(overall=None, coverage=None, screen=None), False),  # legacy screen without evaluation on a job with seniority
])
def test_score_gate(inputs, contacted):
    from app.pipeline.graph import auto_contacts
    assert auto_contacts(inputs) is contacted


def test_contact_hold_reasons():
    from app.pipeline.graph import contact_hold
    assert contact_hold(_inputs()) is None
    assert contact_hold(_inputs(overall=55)).startswith("Skor 55 · bobot dinilai 80%")
    assert "Bisa bahasa Inggris" in contact_hold(_inputs(m2="not_met"))
    assert contact_hold(_inputs(seniority=None, overall=10)) is None


async def test_held_candidate_gets_a_note(app_id, daytime, sent_confirmations, screen_sequence):
    from tests.conftest import _screen, evaluation
    o = _screen()
    o.screen.results[0].status = "partly"  # Perlu dicek
    o.screen.evaluation = evaluation(score=2)  # overall 40
    screen_sequence(o)
    await _job(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set auto_level = 'longgar', seniority = 'mid' "
                           "where id = (select job_id from applications where id = %s)", (app_id,))
    await runner.run_screening(app_id)
    assert await runner.paused_step(app_id) == "hr_shortlist" and sent_confirmations == []
    note = (await db.get_application(app_id))["decision_note"]
    assert note.startswith("Tidak dihubungi otomatis: Skor 40 · bobot dinilai 100%")


async def test_a_screen_without_evaluation_is_offered_a_rescreen(app_id, screen_sequence):
    from tests.conftest import _screen
    o = _screen()
    o.screen.evaluation = None  # legacy screen without part evaluation
    screen_sequence(o)
    await _job(app_id, auto=False)
    await runner.run_screening(app_id)
    assert "rescreen" in await runner.allowed_actions(app_id)


async def test_a_run_paused_before_d16_can_still_be_rescreened(app_id):
    await _job(app_id, auto=False)
    await runner.run_screening(app_id)  # paused at hr_shortlist with a stored list that has no rescreen
    assert "rescreen" not in await runner.allowed_actions(app_id)
    async with db.pool.connection() as conn:  # simulate legacy screen without evaluation
        await conn.execute("update applications set screen = screen - 'evaluation' where id = %s", (app_id,))
    assert "rescreen" in await runner.allowed_actions(app_id)
    await runner.resume(app_id, "rescreen", None)
    assert (await db.get_application(app_id))["screen"]["evaluation"] is not None
    assert "rescreen" not in await runner.allowed_actions(app_id)


async def test_no_held_note_when_something_else_blocks_contact(app_id, daytime, sent_confirmations, screen_sequence):
    from tests.conftest import _screen, evaluation
    o = _screen()
    o.screen.results[0].status = "partly"
    o.screen.recommendation = "reject"  # the AI's reject suggestion is what holds this one, not the score
    o.screen.evaluation = evaluation(score=2)
    screen_sequence(o)
    await _job(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set auto_level = 'longgar', seniority = 'mid' "
                           "where id = (select job_id from applications where id = %s)", (app_id,))
    await runner.run_screening(app_id)
    assert sent_confirmations == [] and (await db.get_application(app_id))["decision_note"] is None


def test_a_file_that_is_not_a_cv_or_shows_nothing_is_never_contacted():
    """6 Dec 2026: a chat screenshot sent as a CV was contacted on a job with no seniority (no score gate)."""
    from app.pipeline.graph import contact_hold
    checklist = {"items": [{"id": "m1", "kind": "must", "text": "Menguasai Excel"}]}
    unknown = {"results": [{"item_id": "m1", "status": "unknown"}]}
    base = {"checklist": checklist, "seniority": None}
    assert contact_hold({**base, "screen": {**unknown, "is_cv": False}, "weight_coverage": 80}) == \
        "Berkas ini bukan CV; minta kandidat mengirim CV"
    assert contact_hold({**base, "screen": unknown, "weight_coverage": 0}) == "CV tidak berisi informasi yang bisa dinilai"
    assert contact_hold({**base, "screen": unknown, "weight_coverage": 40}) is None  # something assessed: the old rule
    assert contact_hold({**base, "screen": {"results": [{"item_id": "m1", "status": "met"}]}, "weight_coverage": 0}) is None


async def test_not_a_cv_goes_to_hr_with_a_note_even_on_longgar(app_id, daytime, sent_confirmations, screen_sequence):
    from app.ai.lane import lane
    from tests.conftest import _screen
    o = _screen()
    o.screen.results[0].status = "met"
    o.screen.is_cv = False
    screen_sequence(o)
    await _job(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set auto_level = 'longgar' where id = (select job_id from applications where id = %s)", (app_id,))
    await runner.run_screening(app_id)
    app = await db.get_application(app_id)
    assert sent_confirmations == [] and app["lane"] == "perlu_dicek"
    from app.pipeline.graph import CV_ASKED
    assert app["decision_note"] == CV_ASKED  # it has an email: the candidate was asked for their CV (test_cv_request)
