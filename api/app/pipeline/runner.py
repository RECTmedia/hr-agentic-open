import asyncio
import uuid
import logging
from collections import defaultdict

from langgraph.types import Command

from app import db
from app.pipeline import graph

log = logging.getLogger(__name__)


class ActionNotAllowed(Exception):
    pass


_graph = None
_screenings: asyncio.Semaphore
_locks: defaultdict[str, asyncio.Lock]
_tasks: set[asyncio.Task]


def init(checkpointer) -> None:
    # asyncio primitives belong to the running event loop, so build them here, not at import.
    global _graph, _screenings, _locks, _tasks
    _graph = graph.build_graph(checkpointer)
    _screenings = asyncio.Semaphore(5)
    # shortcut: in-process lock, assumes one uvicorn worker; move to pg_advisory_xact_lock if the API ever scales out
    _locks = defaultdict(asyncio.Lock)
    _tasks = set()  # keeps fire-and-forget tasks referenced so they aren't garbage-collected


def _cfg(application_id: str) -> dict:
    return {"configurable": {"thread_id": application_id}}


def _failed(snap) -> bool:
    # Pending work but no interrupt: a node raised after the last checkpoint (or the process died mid-node).
    return bool(snap.next) and not snap.interrupts


async def run_screening(application_id: str) -> None:
    # The lock goes first so a queued screening can't start after HR acted on the application, and keeps
    # resume() from retrying a run that is still in flight.
    async with _locks[application_id], _screenings:
        await _graph.ainvoke({"application_id": application_id}, _cfg(application_id))


async def _retry(application_id: str) -> None:
    async with _locks[application_id]:
        await _graph.ainvoke(None, _cfg(application_id))


async def _logged(run, application_id: str) -> None:
    try:
        await run
    except Exception:  # the thread stays retryable; recover_stuck retries it on the next start
        log.exception("pipeline run failed for application %s", application_id)


def _spawn(run, application_id: str) -> None:
    task = asyncio.create_task(_logged(run, application_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def start_screening(application_id: str) -> None:
    _spawn(run_screening(application_id), application_id)


async def allowed_actions(application_id: str) -> list[str]:
    snap = await _graph.aget_state(_cfg(application_id))
    allowed = [a for t in snap.tasks for i in t.interrupts for a in i.value["allowed"]]
    steps = [i.value["step"] for t in snap.tasks for i in t.interrupts]
    # A legacy screen made before part scores were introduced can be rescreened, also from a run whose stored list predates that;
    # so can a file that is not a CV (6 Dec 2026): the candidate's new CV replaces it
    if steps == ["hr_shortlist"] and "rescreen" not in allowed:
        screen = ((await db.get_application(application_id)) or {}).get("screen")
        if screen is not None and (not screen.get("evaluation") or screen.get("is_cv") is False):
            allowed.append("rescreen")
    return allowed


async def paused_step(application_id: str) -> str | None:
    snap = await _graph.aget_state(_cfg(application_id))
    return next((i.value["step"] for t in snap.tasks for i in t.interrupts), None)


_ANY_STEP = object()


async def resume(application_id: str, action: str, by_user: str | None, step: str | None | object = _ANY_STEP) -> dict:
    """step: the paused step (None: not paused) the caller checked the user's role at; refused if it differs now.
    Leave it out for callers whose action has no role rule. Returns the run's state after the action."""
    cfg = _cfg(application_id)
    async with _locks[application_id]:
        snap = await _graph.aget_state(cfg)
        if _failed(snap):  # finish the step that failed last time first; if it fails again, the error propagates
            values = await _graph.ainvoke(None, cfg)
            if snap.values.get("action") == action:
                return values  # that retry was this same action
        if action not in await allowed_actions(application_id):
            raise ActionNotAllowed(action)
        if step is not _ANY_STEP and await paused_step(application_id) != step:
            raise ActionNotAllowed(action)
        # request: this action's own key, so a step that re-runs after a restart can tell it already sent
        return await _graph.ainvoke(Command(resume={"action": action, "by": by_user, "request": uuid.uuid4().hex}), cfg)


def resume_later(application_id: str, action: str, by_user: str | None) -> None:
    _spawn(resume(application_id, action, by_user), application_id)


async def recover_stuck() -> int:
    screening = await db.applications_in_stage("screening")
    for application_id in screening:
        start_screening(application_id)  # from START
    # shortcut: one checkpoint read per application at startup; fine for hundreds, query checkpoints if startup slows
    failed = [
        a for a in await db.application_ids()
        if a not in screening and _failed(await _graph.aget_state(_cfg(a)))
    ]
    for application_id in failed:
        _spawn(_retry(application_id), application_id)
    # A booking stored just before a restart, whose run never resumed: the next Cal.com check would call it known
    # and change nothing, so Bahan wawancara would never come. Resume those here.
    booked = [a for a in await db.applications_in_stage("interview_invited")
              if a not in failed and (i := await db.latest_interview(a)) and i["status"] == "booked"
              and "booked" in await allowed_actions(a)]
    for application_id in booked:
        resume_later(application_id, "booked", None)
    return len(screening) + len(failed) + len(booked)
