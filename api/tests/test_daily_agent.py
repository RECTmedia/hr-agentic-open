"""The 06:30 morning run: one agent pass over the open jobs that leaves cards and a summary."""
import logging
from datetime import date

import pytest
from langchain.agents.middleware import ContextEditingMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import AIMessage

from app import db
from app.agent import daily
from app.chat import actions
from app.chat.agent import CLEAR_TOOL_OUTPUTS_OVER, ChatContext
from app.chat.tools import READ_TOOLS, chase_confirmations, chase_followups
from app.config import settings
from tests.conftest import ScriptedChatModel
from tests.test_chat_actions import _call, _stale_invite
from tests.test_report_data import _screened_job

DAY = date(2026, 12, 7)


def _model(*messages) -> ScriptedChatModel:
    return ScriptedChatModel(messages=iter(messages))


def _calls(*names) -> AIMessage:
    return AIMessage(content="", tool_calls=[_call(n, {}, f"call_{i}") for i, n in enumerate(names)])


async def _row(run_date=DAY) -> dict:
    async with db.pool.connection() as conn:
        return await (await conn.execute("select * from agent_runs where run_date = %s", (run_date,))).fetchone()


async def test_run_writes_summary_tokens_and_cards(app_id, hr_user):
    await _stale_invite(app_id, hr_user.id)
    model = _model(
        _calls("pipeline_status"),
        _calls("chase_followups"),
        AIMessage(content="1 candidate has not booked.", usage_metadata={"input_tokens": 30, "output_tokens": 5, "total_tokens": 35}),
    )
    assert await daily.run_daily(DAY, model) == {"status": "done", "cards": 1}
    row = await _row()
    assert row["status"] == "done" and row["summary"] == "1 candidate has not booked."
    assert row["tool_calls"] == 2 and row["tokens_in"] == 30 and row["tokens_out"] == 5
    assert row["finished_at"] and row["error"] is None
    [card] = await actions.morning_cards(DAY)
    assert card["kind"] == "resend_invite"
    assert "Start the morning run for 2026-12-07." in str(model.calls[0][-1].content)


async def test_second_trigger_same_day_is_skipped(db_pool):
    first = _model(AIMessage(content="Quiet."))
    assert (await daily.run_daily(DAY, first))["status"] == "done"
    second = _model(AIMessage(content="again"))
    assert await daily.run_daily(DAY, second) == {"status": "skipped"}
    assert second.calls == [] and (await _row())["summary"] == "Quiet."


async def test_model_error_marks_the_run_failed(db_pool, caplog):
    import httpx
    from openai import APIConnectionError

    boom = APIConnectionError(request=httpx.Request("POST", "http://x"))
    with caplog.at_level(logging.INFO):
        assert await daily.run_daily(DAY, _model(boom)) == {"status": "failed"}
    row = await _row()
    assert row["status"] == "failed" and row["error"] == "APIConnectionError" and row["finished_at"]
    assert await actions.morning_cards(DAY) == []
    assert "APIConnectionError" in caplog.text
    # a failed run stays failed for the day
    assert await daily.run_daily(DAY, _model(AIMessage(content="x"))) == {"status": "skipped"}


async def test_quiet_day(db_pool):
    assert await daily.run_daily(DAY, _model(_calls("pipeline_status"), AIMessage(content="No open jobs today."))) == {
        "status": "done", "cards": 0,
    }
    row = await _row()
    assert row["summary"] == "No open jobs today." and row["tool_calls"] == 1


async def test_tool_call_limit_ends_the_run(db_pool):
    model = _model(*[_calls("pipeline_status") for _ in range(35)], AIMessage(content="never reached"))
    assert (await daily.run_daily(DAY, model))["status"] == "done"
    row = await _row()
    assert row["tool_calls"] == 30 and len(model.calls) <= 31
    assert row["summary"] == daily.NO_SUMMARY


async def test_model_call_limit_also_gives_the_fallback(db_pool, monkeypatch):
    # the tool limit is raised out of the way, so the model call limit (40) is the one that ends the run
    monkeypatch.setattr(daily, "ToolCallLimitMiddleware", lambda **kw: ToolCallLimitMiddleware(run_limit=100, exit_behavior="end"))
    model = _model(*[_calls("pipeline_status") for _ in range(45)])
    assert (await daily.run_daily(DAY, model))["status"] == "done"
    assert (await _row())["summary"] == daily.NO_SUMMARY and len(model.calls) == 40


async def test_empty_final_message_gives_the_fallback(db_pool):
    chatter = AIMessage(content="Checking the jobs now.", tool_calls=[_call("pipeline_status", {}, "call_0")])
    await daily.run_daily(DAY, _model(chatter, AIMessage(content="")))
    assert (await _row())["summary"] == daily.NO_SUMMARY


async def test_run_has_no_reject_or_upload_tools():
    tools = daily.build(_model()).get_graph().nodes["tools"].data.tools_by_name
    assert set(tools) == {t.name for t in READ_TOOLS + [chase_followups, chase_confirmations]}
    assert not {"bulk_reject", "prepare_rejection_groups", "upload_cvs", "add_to_job", "draft_job_description"} & set(tools)


async def test_cron_guard(client, monkeypatch):
    monkeypatch.setattr(settings, "cron_secret", "")
    assert (await client.post("/cron/daily-agent", headers={"X-Cron-Secret": "x"})).status_code == 503
    monkeypatch.setattr(settings, "cron_secret", "s3cret")
    assert (await client.post("/cron/daily-agent", headers={"X-Cron-Secret": "wrong"})).status_code == 401
    assert (await client.post("/cron/daily-agent")).status_code == 401

    async def fake(today, model=None):
        return {"status": "done", "cards": 0}
    monkeypatch.setattr(daily, "run_daily", fake)
    r = await client.post("/cron/daily-agent", headers={"X-Cron-Secret": "s3cret"})
    assert r.status_code == 200 and r.json() == {"status": "done", "cards": 0}


def test_wib_today_is_a_date():
    assert isinstance(daily.wib_today(), date)


async def test_today_gives_run_insights_and_cards(client, as_user, hr_user, ceo_user, app_id, monkeypatch):
    monkeypatch.setattr(daily, "wib_today", lambda: DAY)
    await _stale_invite(app_id, hr_user.id)
    await _screened_job(2, 20)
    await daily.run_daily(DAY, _model(_calls("chase_followups"), AIMessage(content="1 candidate has not booked.")))
    as_user(hr_user)
    body = (await client.get("/agent/today")).json()
    assert body["run"]["status"] == "done" and body["run"]["summary"] == "1 candidate has not booked." and body["run"]["finished_at"]
    assert body["insights"]["not_booked"] == 1 and body["insights"]["needs_review"] == 20
    assert body["insights"]["checklist"].startswith('Sedikit CV yang memenuhi "Menguasai Excel": 2 dari 20 yang dinilai')
    assert [c["kind"] for c in body["cards"]] == ["resend_invite"]
    as_user(ceo_user)
    r = await client.get("/agent/today")
    assert r.status_code == 200 and r.json()["cards"] == body["cards"]


async def test_today_without_a_run(client, as_user, hr_user, monkeypatch):
    monkeypatch.setattr(daily, "wib_today", lambda: DAY)
    as_user(hr_user)
    r = await client.get("/agent/today")
    assert r.status_code == 200 and r.json() == {"run": None, "can_rerun": False, "insights": {"needs_review": 0, "not_booked": 0, "checklist": None}, "cards": []}


async def test_today_requires_sign_in(client, db_pool):
    assert (await client.get("/agent/today")).status_code == 401


async def test_startup_fails_a_run_and_an_email_left_unfinished(db_pool):
    other = date(2026, 12, 8)
    async with db.pool.connection() as conn:
        await conn.execute("insert into agent_runs (run_date) values (%s)", (DAY,))
        await conn.execute("insert into agent_runs (run_date, status) values (%s, 'done')", (other,))
        await conn.execute("insert into daily_emails (run_date) values (%s)", (DAY,))
        await conn.execute("insert into daily_emails (run_date, status) values (%s, 'sent')", (other,))
    await daily.fail_unfinished()
    async with db.pool.connection() as conn:
        runs = await (await conn.execute("select * from agent_runs order by run_date")).fetchall()
        mails = await (await conn.execute("select * from daily_emails order by run_date")).fetchall()
    for rows in (runs, mails):
        assert [(r["status"], r["error"]) for r in rows] == [("failed", "Restarted"), (rows[1]["status"], None)]
        assert rows[0]["finished_at"] and rows[1]["status"] != "failed"


def test_the_run_trims_old_tool_outputs(monkeypatch):
    seen = {}
    monkeypatch.setattr(daily, "create_agent", lambda *a, **kw: seen.update(kw))
    daily.build(object())
    [edit] = [m for m in seen["middleware"] if isinstance(m, ContextEditingMiddleware)].pop().edits
    assert edit.trigger == CLEAR_TOOL_OUTPUTS_OVER and edit.keep == 4
    assert {type(m) for m in seen["middleware"]} >= {ToolCallLimitMiddleware, ModelCallLimitMiddleware}


# Re-running the morning routine on the same day: "Jalankan kerja pagi sekarang".

async def _status(today) -> str | None:
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select status from agent_runs where run_date = %s", (today,))).fetchone()
    return row["status"] if row else None


async def _set(today, status) -> None:
    async with db.pool.connection() as conn:
        await conn.execute("update agent_runs set status = %s, finished_at = now() where run_date = %s", (status, today))


async def test_who_may_start_the_run_again(client, monkeypatch):
    from datetime import date as d
    from app.agent import daily as daily_mod
    from app.config import settings as s
    today = d(2026, 12, 7)
    assert await daily_mod.claim(today) is True and await daily_mod.claim(today, again=True) is False  # still running
    await _set(today, "failed")
    assert await daily_mod.claim(today) is False  # the cron never retries a failed day
    assert await daily_mod.claim(today, again=True) is True and await _status(today) == "running"  # HR's button does
    await _set(today, "done")
    assert await daily_mod.claim(today, again=True) is False  # product: once a day
    monkeypatch.setattr(s, "daily_rerun", True)
    assert await daily_mod.claim(today, again=True) is True  # workshop / demo: again and again


async def test_run_now_starts_in_the_background_and_says_why_not(client, as_user, hr_user, ceo_user, monkeypatch):
    import asyncio
    from app import main as main_mod
    from app.agent import daily as daily_mod
    started = asyncio.Event()

    async def fake_execute(today, model=None):
        started.set()
        await _set(today, "done")
        return {"status": "done"}
    monkeypatch.setattr(daily_mod, "execute", fake_execute)
    as_user(ceo_user)
    assert (await client.post("/agent/run-now")).status_code == 403
    as_user(hr_user)
    r = await client.post("/agent/run-now")
    assert r.status_code == 202
    await asyncio.wait_for(started.wait(), 5)
    await asyncio.gather(*main_mod._runs)
    r = await client.post("/agent/run-now")
    assert r.status_code == 409 and r.json()["detail"].startswith("Sudah berjalan hari ini pukul ")
    assert (await client.get("/agent/today")).json()["can_rerun"] is False
