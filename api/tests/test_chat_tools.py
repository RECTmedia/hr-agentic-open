import json
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from app import db
from app.ai.brief import BriefOutcome
from app.chat import queries, tools
from app.pipeline import runner
from tests.conftest import _open_job, fixed_brief


async def _apply(job_id: str, name: str) -> str:
    return await db.create_application(job_id, f"{job_id}/{name}.pdf", f"{name}.pdf", "application/pdf")


async def _set(app_id: str, **cols) -> None:
    sets = ", ".join(f"{c} = %s" for c in cols)
    async with db.pool.connection() as conn:
        await conn.execute(f"update applications set {sets} where id = %s", (*cols.values(), app_id))


async def test_search_filters_by_job_stage_text_and_score(app_id):
    job_a = (await db.get_application(app_id))["job_id"]
    job_b = await _open_job()
    second, third = await _apply(str(job_a), "budi"), await _apply(job_b, "citra")
    await _set(app_id, stage="shortlisted", skills_score=80)
    await _set(second, stage="needs_review", skills_score=40)
    await _set(third, stage="needs_review", skills_score=60)

    everyone = await queries.search_candidates(None, None, None)
    assert [r["skills_score"] for r in everyone] == [80, 60, 40]
    assert {r["name"] for r in everyone} == {"cv.pdf", "budi.pdf", "citra.pdf"}
    assert all("lane" in r for r in everyone)
    assert {r["application_id"] for r in await queries.search_candidates(None, job_b, None)} == {third}
    assert {r["application_id"] for r in await queries.search_candidates(None, None, "needs_review")} == {second, third}
    assert [r["application_id"] for r in await queries.search_candidates("BUDI", None, None)] == [second]
    assert [r["application_id"] for r in await queries.search_candidates(None, None, None, below_skills_score=50)] == [second]
    assert len(await queries.search_candidates(None, None, None, limit=1)) == 1
    assert await queries.search_candidates(None, "not-a-uuid", None) == []


async def test_candidate_detail_has_evidence_but_no_cv_text(app_id):
    await runner.run_screening(app_id)
    await db.save_brief(app_id, BriefOutcome(fixed_brief(), None, None), "m")
    await db.upsert_interview(app_id, "uid1", datetime(2026, 12, 9, 3, tzinfo=timezone.utc), None, None)
    async with db.pool.connection() as conn:
        await conn.execute("update interviews set notes = 'Kuat di Excel' where application_id = %s", (app_id,))
    detail = await queries.candidate_detail(app_id)
    assert detail["name"] == "Ani" and detail["email"] == "a@example.com"
    assert detail["checklist"][0] == {"text": "Menguasai Excel", "kind": "must", "status": "met", "evidence": "Menguasai Excel"}
    assert detail["brief"]["summary"] == "Ringkasan"
    assert detail["interview"] == {"start_at": "2026-12-09T03:00:00+00:00", "status": "booked", "notes": "Kuat di Excel"}
    assert detail["history"][0]["to_stage"] == "screening"
    assert "phone" not in json.dumps(detail) and "profile" not in detail and "0812" not in json.dumps(detail)


async def test_candidate_detail_unknown_id_is_none(db_pool):
    assert await queries.candidate_detail("00000000-0000-0000-0000-000000000000") is None
    assert await queries.candidate_detail("nope") is None
    assert json.loads(await tools.get_candidate.ainvoke({"application_id": "nope"}))["error"]


async def test_pipeline_status_counts_and_not_booked(app_id):
    job_id = str((await db.get_application(app_id))["job_id"])
    fresh = await _apply(job_id, "fresh")
    await _set(app_id, stage="interview_invited")
    await _set(fresh, stage="interview_invited")
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage, at) "
            "values (%s, 'shortlisted', 'interview_invited', now() - interval '3 days')", (app_id,)
        )
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage) values (%s, 'shortlisted', 'interview_invited')",
            (fresh,),
        )
    [row] = await queries.pipeline_status(job_id)
    assert row["title"] == "Finance Manager" and row["counts"] == {"interview_invited": 2} and row["waiting_on_hr"] == 0
    assert [r["application_id"] for r in row["not_booked_2_days"]] == [app_id]
    assert await queries.pipeline_status("not-a-uuid") == []


async def _invited(app_id: str, days_ago: int = 3) -> None:
    await _set(app_id, stage="interview_invited")
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage, at) "
            "values (%s, 'shortlisted', 'interview_invited', now() - make_interval(days => %s))", (app_id, days_ago)
        )


async def _not_booked(app_id: str) -> list[tuple[str, bool]]:
    """(application id, emailed_recently) for each candidate the chat lists as not booked."""
    [row] = await queries.pipeline_status(str((await db.get_application(app_id))["job_id"]))
    return [(r["application_id"], r["emailed_recently"]) for r in row["not_booked_2_days"]]


async def _reminded(app_id: str, ago: str) -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into reminders (application_id, stage, sent_at) values (%s, 'interview_invited', now() - %s::interval)",
            (app_id, ago),
        )


async def _resent(app_id: str, ago: str, status: str = "done") -> None:
    """A morning-run card of kind resend_invite, decided `ago` ago."""
    async with db.pool.connection() as conn:
        await conn.execute("insert into agent_runs (run_date) values (current_date) on conflict do nothing")
        await conn.execute(
            "insert into pending_actions (agent_run_date, kind, summary, payload, status, decided_at) "
            "values (current_date, 'resend_invite', 's', %s, %s, now() - %s::interval)",
            (Jsonb({"items": [{"id": app_id, "label": "x"}]}), status, ago),
        )


async def test_not_booked_still_lists_a_candidate_reminded_in_the_last_2_days(app_id):
    await _invited(app_id)
    await _reminded(app_id, "1 day")
    assert await _not_booked(app_id) == [(app_id, True)]  # the chat still reports them; only the chase skips them


async def test_not_booked_marks_a_candidate_re_sent_in_the_last_2_days(app_id):
    await _invited(app_id)
    await _resent(app_id, "1 day")
    assert await _not_booked(app_id) == [(app_id, True)]


async def test_not_booked_contact_over_2_days_ago_is_not_recent(app_id):
    await _invited(app_id, days_ago=5)
    await _reminded(app_id, "3 days")
    await _resent(app_id, "3 days")
    assert await _not_booked(app_id) == [(app_id, False)]


async def test_not_booked_ignores_a_re_send_that_was_not_confirmed(app_id):
    await _invited(app_id)
    await _resent(app_id, "1 hour", status="pending")  # yesterday's pending card is replaced, not respected
    assert await _not_booked(app_id) == [(app_id, False)]


async def test_compare_needs_two_to_five_ids(app_id):
    one = json.loads(await tools.compare_candidates.ainvoke({"application_ids": [app_id]}))
    assert "error" in one
    two = json.loads(await tools.compare_candidates.ainvoke({"application_ids": [app_id, app_id]}))
    assert len(two["candidates"]) == 2 and "history" not in two["candidates"][0]
    assert len(tools.READ_TOOLS) == 19  # job_checklist (draft checklists), then the 6 Dec 2026 read tools


async def test_chat_candidate_tools_hide_family_sentences(app_id):
    await db.upsert_interview(app_id, "uid1", datetime(2026, 12, 9, 3, tzinfo=timezone.utc), None, None)
    async with db.pool.connection() as conn:
        await conn.execute("update interviews set notes = 'Rajin. Sedang hamil 5 bulan.' where application_id = %s", (app_id,))
    await runner.run_screening(app_id)
    one = await tools.get_candidate.ainvoke({"application_id": app_id})
    two = await tools.compare_candidates.ainvoke({"application_ids": [app_id, app_id]})
    for out in (one, two):
        assert "Rajin." in out and "hamil" not in out
    assert "hamil" in (await queries.candidate_detail(app_id))["interview"]["notes"]  # the reports keep HR's notes as written


async def test_todays_interviews_lists_brief_status(app_id):
    from datetime import timedelta

    from app.reports.render import WIB

    job_id = str((await db.get_application(app_id))["job_id"])
    noon = datetime.now(WIB).replace(hour=12, minute=0, second=0, microsecond=0)
    ready, failed, pending, cancelled, tomorrow = [app_id] + [await _apply(job_id, n) for n in "bcde"]
    await db.save_brief(ready, BriefOutcome(fixed_brief(), None, None), "m")
    await _set(failed, brief_error="unreadable")
    for n, (a, start) in enumerate([(ready, noon), (failed, noon), (pending, noon), (cancelled, noon), (tomorrow, noon + timedelta(days=1))]):
        await db.upsert_interview(a, f"uid{n}", start + timedelta(minutes=n), None, None)
    async with db.pool.connection() as conn:
        await conn.execute("update interviews set status = 'cancelled' where application_id = %s", (cancelled,))
    rows = json.loads(await tools.todays_interviews.ainvoke({}))
    assert [(r["name"], r["brief"]) for r in rows] == [("cv.pdf", "ready"), ("b.pdf", "failed"), ("c.pdf", "pending")]
    assert rows[0]["job_title"] == "Finance Manager" and rows[0]["start_at"].endswith("+07:00")
    assert tools.todays_interviews in tools.READ_TOOLS


async def test_compare_same_basis(app_id):
    job_id = str((await db.get_application(app_id))["job_id"])
    other = await _apply(job_id, "budi")
    for a in (app_id, other):
        await runner.run_screening(a)
    out = json.loads(await tools.compare_candidates.ainvoke({"application_ids": [app_id, other]}))
    assert out["same_basis"] is True and out["note"] is None
    a = out["candidates"][0]["assessment"]
    assert [p["part"] for p in a["parts"]] == ["competency", "experience", "ownership", "leadership", "strategic"]
    assert a["parts"][0]["label"] == "Kompetensi" and a["parts"][0]["score"] == 4 and a["parts"][0]["weight"] == 60
    assert (a["overall"], a["coverage"], a["eligibility"], a["potential"]) == (80, 100, "memenuhi", "normal")


async def test_compare_mixed_basis(app_id):
    other = await _apply(await _open_job(), "citra")
    for a in (app_id, other):
        await runner.run_screening(a)
    out = json.loads(await tools.compare_candidates.ainvoke({"application_ids": [app_id, other]}))
    assert out["same_basis"] is False and "jangan diperingkat" in out["note"]


async def test_compare_old_screen(app_id):
    job_id = str((await db.get_application(app_id))["job_id"])
    other = await _apply(job_id, "dewi")
    for a in (app_id, other):
        await runner.run_screening(a)
    async with db.pool.connection() as conn:
        await conn.execute("update applications set screen = screen - 'evaluation' where id = %s", (other,))
    out = json.loads(await tools.compare_candidates.ainvoke({"application_ids": [app_id, other]}))
    assert out["same_basis"] is False and out["candidates"][1]["assessment"] is None
