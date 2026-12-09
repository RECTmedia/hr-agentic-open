"""The 06:30 morning run: the chat agent works through the open jobs with no one typing and leaves cards and a summary."""
import logging
from datetime import date, datetime

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ClearToolUsesEdit,
    ContextEditingMiddleware,
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.config import settings
from app import db
from app.ai.llm import get_llm
from app.chat import actions
from app.chat.agent import CLEAR_TOOL_OUTPUTS_OVER, SYSTEM_PROMPT, ChatContext
from app.chat.tools import READ_TOOLS, chase_confirmations, chase_followups
from app.reports.render import WIB

log = logging.getLogger(__name__)

GOAL = """Standing instruction for the morning run. No one is typing: work through this alone.
- Go through every open job.
- Find stuck candidates with pipeline_status, or with make_report "attention".
- Check today's interviews with todays_interviews, and name any candidate whose interview brief failed.
- Check each job's checklist pass rates with checklist_pass_rates.
- For candidates who were invited 2 or more days ago and have not booked, prepare follow-up cards with chase_followups.
- For candidates asked to confirm 2 or more days ago who have not answered, prepare a card with chase_confirmations.
- Name candidates who answered and wait for HR to approve "Siap wawancara" (pipeline_status: confirming, answered).
- Finish with a plain-text summary for HR in Bahasa Indonesia, 3 to 6 short lines, most important first. No Markdown. \
Say that cards \
are waiting for HR to confirm, never that the work is done."""


NO_SUMMARY = "Kerja pagi mencapai batasnya sebelum sempat menulis ringkasan."
# The middlewares mark their injected AIMessage by content only (no name or additional_kwargs), so match the prefixes.
LIMIT_TEXTS = ("Tool call limit reached:", "Model call limits exceeded:")


def wib_today() -> date:
    return datetime.now(WIB).date()


def build(model=None):
    # No checkpointer: a morning run is one pass. Never upload_cvs or the other action tools: upload_cvs needs a chat session.
    return create_agent(
        model or get_llm(),
        READ_TOOLS + [chase_followups, chase_confirmations],
        system_prompt=SYSTEM_PROMPT + "\n\n" + GOAL,
        context_schema=ChatContext,
        middleware=[
            ContextEditingMiddleware(edits=[ClearToolUsesEdit(trigger=CLEAR_TOOL_OUTPUTS_OVER, keep=4)]),
            ToolCallLimitMiddleware(run_limit=30, exit_behavior="end"),
            ModelCallLimitMiddleware(run_limit=40, exit_behavior="end"),
        ],
    )


def _text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, list):
        content = "".join(b if isinstance(b, str) else b.get("text", "") for b in content)
    return content.strip()


async def fail_unfinished() -> None:
    """At startup, like fail_running_cards: one uvicorn worker, so a run or email still in flight was killed by the restart."""
    async with db.pool.connection() as conn:
        for table, open_status in (("agent_runs", "running"), ("daily_emails", "sending")):
            await conn.execute(
                f"update {table} set status = 'failed', error = 'Restarted', finished_at = now() where status = %s", (open_status,)
            )


async def claim(today: date, again: bool = False) -> bool:
    """Takes today's run. The cron only ever starts it once. HR's button (again=True) may also restart a failed run,
    and with DAILY_RERUN (workshop, demo) a finished one; never one that is still running."""
    redo = ("failed", "done") if again and settings.daily_rerun else ("failed",) if again else ()
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "insert into agent_runs (run_date) values (%s) on conflict (run_date) do update set status = 'running', "
            "summary = null, error = null, tool_calls = 0, tokens_in = 0, tokens_out = 0, started_at = now(), finished_at = null "
            "where agent_runs.status = any(%s) returning run_date",
            (today, list(redo)),
        )).fetchone()
    return row is not None


async def run_daily(today: date, model=None) -> dict:
    if not await claim(today):
        return {"status": "skipped"}
    return await execute(today, model)


async def execute(today: date, model=None) -> dict:
    """The run itself, once claim() has taken the day."""
    try:
        result = await build(model).ainvoke(
            {"messages": [HumanMessage(f"Start the morning run for {today}.")]},
            context=ChatContext(role="hr", agent_run_date=today),
        )
        messages = result["messages"]
        ai = [m for m in messages if isinstance(m, AIMessage)]
        usage = [m.usage_metadata or {} for m in ai]
        summary = _text(ai[-1]) if ai else ""
        if not summary or summary.startswith(LIMIT_TEXTS):
            summary = NO_SUMMARY
        # a call over the limit is answered with an error ToolMessage and never ran
        calls = sum(1 for m in messages if isinstance(m, ToolMessage) and m.status != "error")
        cards = len(await actions.morning_cards(today))
        async with db.pool.connection() as conn:
            await conn.execute(
                "update agent_runs set status = 'done', summary = %s, tool_calls = %s, tokens_in = %s, tokens_out = %s, "
                "finished_at = now() where run_date = %s",
                (summary, calls, sum(u.get("input_tokens", 0) for u in usage), sum(u.get("output_tokens", 0) for u in usage), today),
            )
        return {"status": "done", "cards": cards}
    except Exception as e:
        log.error("morning run for %s failed: %s", today, type(e).__name__)  # the type only: the message may hold CV text
        async with db.pool.connection() as conn:
            await conn.execute(
                "update agent_runs set status = 'failed', error = %s, finished_at = now() where run_date = %s",
                (type(e).__name__, today),
            )
        return {"status": "failed"}
