"""Practice mode (Manager + 2 workers): the answer version needs no fallback; the practice version that fails at each stage still
gives exactly 1 invite after HR's click and 1 Bahan wawancara after the booking; the product never runs any of it."""
import asyncio

import pytest

from app import db, workshop
from app.config import settings
from app.pipeline import runner
from tests.conftest import to_invited

ANSWER, PRACTICE = "jawaban/manager.py", "agents/manager.py"


@pytest.fixture
def w9(monkeypatch):
    monkeypatch.setattr(settings, "workshop_w9_enabled", True)
    monkeypatch.setattr(settings, "workshop_ai_dir", str(__import__("pathlib").Path(__file__).resolve().parents[2] / "workshop-ai"))
    return lambda version: monkeypatch.setattr(settings, "workshop_manager", version)


async def _rows(app_id: str) -> dict:
    async with db.pool.connection() as conn:
        tasks = await (await conn.execute(
            "select task, status, fallback from workshop_agent_tasks where application_id = %s", (app_id,))).fetchall()
        kinds = await (await conn.execute(
            "select t.task, e.actor, e.kind from workshop_agent_events e join workshop_agent_tasks t on t.id = e.task_id "
            "where t.application_id = %s order by e.at, e.id", (app_id,))).fetchall()
        briefs = (await (await conn.execute(
            "select count(*) as n from ai_runs where application_id = %s and step = 'brief'", (app_id,))).fetchone())["n"]
    return {"tasks": {t["task"]: (t["status"], t["fallback"]) for t in tasks}, "events": [tuple(k.values()) for k in kinds], "briefs": briefs}


async def _book(app_id: str) -> None:
    await db.upsert_interview(app_id, "b-1", __import__("datetime").datetime(2026, 12, 10, 3, tzinfo=__import__("datetime").timezone.utc), None, None)
    await runner.resume(app_id, "booked", None)


async def test_the_answer_version_runs_every_stage_without_a_fallback(app_id, w9, sent_invites):
    w9(ANSWER)
    await runner.run_screening(app_id)
    await asyncio.gather(*workshop._tasks)
    await to_invited(app_id)
    assert len(sent_invites) == 1 and sent_invites[0][1].startswith("https://")
    assert (await _rows(app_id))["tasks"]["bahan_wawancara"] == ("menunggu_booking", None)
    await _book(app_id)
    r = await _rows(app_id)
    assert r["tasks"] == {"ringkas_screening": ("selesai", None), "link_undangan": ("selesai", None), "bahan_wawancara": ("selesai", None)}
    assert ("link_undangan", "manager", "delegated") in r["events"] and r["briefs"] == 1
    delegated = [e for e in r["events"] if e[1] == "manager" and e[2] == "delegated"]
    assert [e[0] for e in delegated] == ["ringkas_screening", "link_undangan"]  # the booking is not a Manager trigger
    assert ("bahan_wawancara", "worker", "started") in r["events"]  # the waiting worker continued
    from app import activity, agents
    from app.agent import daily
    team = (await agents.status(daily.wib_today()))["workshop"]
    assert set(team["workers"]) == {"penilai_cv", "penjadwal"} and team["events"][0]["worker"].startswith("Worker · ")
    roles = {s["role"] for s in await activity.trail(app_id)}
    assert {"Manager", "Worker · Penilai CV", "Worker · Penjadwal & Wawancara"} <= roles


async def test_the_unfinished_practice_falls_back_once_per_stage(app_id, w9, sent_invites):
    w9(PRACTICE)  # every node raises NotImplementedError
    await runner.run_screening(app_id)
    await asyncio.gather(*workshop._tasks)
    await to_invited(app_id)
    await _book(app_id)
    r = await _rows(app_id)
    assert len(sent_invites) == 1 and r["briefs"] == 1  # the flow still reaches the booking, nothing twice
    assert r["tasks"]["link_undangan"] == ("gagal", "berhasil") and r["tasks"]["bahan_wawancara"] == ("gagal", "berhasil")
    assert r["tasks"]["ringkas_screening"] == ("gagal", None)  # nothing waits on the summary: no fallback needed
    assert (await db.get_application(app_id))["stage"] == "interview_booked"


async def test_a_slow_worker_is_cut_off_and_its_late_result_ignored(app_id, w9, sent_invites, monkeypatch):
    w9(ANSWER)
    monkeypatch.setitem(workshop.EVENTS, "invite_approved", ("penjadwal", "link_undangan", 0.01))
    real = workshop._booking_link

    async def slow(application_id):
        await asyncio.sleep(0.2)
        return await real(application_id)
    monkeypatch.setattr(workshop, "_booking_link", slow)
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await asyncio.sleep(0.3)
    assert len(sent_invites) == 1 and (await _rows(app_id))["tasks"]["link_undangan"] == ("gagal", "berhasil")


async def test_the_product_never_runs_the_workshop(app_id, sent_invites):
    assert settings.workshop_w9_enabled is False
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await _book(app_id)
    assert (await _rows(app_id))["tasks"] == {} and len(sent_invites) == 1


async def test_an_empty_brief_is_never_shown_as_success(app_id, w9, sent_invites, brief_sequence):
    from app.ai.brief import BriefOutcome
    from tests.conftest import fixed_brief
    w9(ANSWER)
    brief_sequence(BriefOutcome(None, "failed_checks", "no questions"), BriefOutcome(fixed_brief(), None, None))
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await _book(app_id)
    r = await _rows(app_id)  # the worker's empty brief failed; the product tool's real one was stored
    assert r["tasks"]["bahan_wawancara"] == ("gagal", "berhasil") and r["briefs"] == 1


async def test_a_fallback_without_questions_is_cadangan_gagal(app_id, w9, sent_invites, brief_sequence):
    from app.ai.brief import BriefOutcome
    w9(PRACTICE)
    brief_sequence(BriefOutcome(None, "failed_checks", "no questions"))
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await _book(app_id)
    assert (await _rows(app_id))["tasks"]["bahan_wawancara"] == ("gagal", "gagal")
