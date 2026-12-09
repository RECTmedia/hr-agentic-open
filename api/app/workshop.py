"""Practice mode: Manager + 2 workers (workshop-ai/). Active only when WORKSHOP_W9_ENABLED=true;
by default the application uses its two built-in agents and never runs this.

The participant writes the Manager in workshop-ai/agents/manager.py (loaded fresh on every event, so an edit counts
at once). The app owns everything around it: what is recorded, the time limits, and the fallback. The pipeline step
that calls run() falls back to the product tool when the worker fails, times out or isn't written yet, so the flow
still reaches the booking. One task row per application and task keeps an invite or a brief from being made twice.

Contract for manager.py:  build_manager(tools: Tools) -> a compiled LangGraph graph. Its input is
{"event": "screening_saved" | "invite_approved" | "booking_saved", "application_id": str}; its final state has
"result": the worker's output (a summary str, the booking link str, or the brief outcome)."""
import asyncio
import importlib.util
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from app import calcom, db, storage
from app.ai import brief, usage
from app.ai.schemas import Checklist
from app.config import settings

log = logging.getLogger(__name__)

# event -> (worker, task, seconds the worker gets). The Manager decides the delegation; this is what the app expects.
EVENTS = {
    "screening_saved": ("penilai_cv", "ringkas_screening", 20),
    "invite_approved": ("penjadwal", "link_undangan", 20),  # HR is waiting after the click
    "booking_saved": ("penjadwal", "bahan_wawancara", 90),
}
TASK_TEXT = {"ringkas_screening": "Merangkum hasil penilaian CV", "link_undangan": "Membuat link undangan wawancara",
             "bahan_wawancara": "Menyiapkan bahan wawancara"}
WORKER_TEXT = {"penilai_cv": "Worker · Penilai CV", "penjadwal": "Worker · Penjadwal & Wawancara"}
_tasks: set[asyncio.Task] = set()


def enabled() -> bool:
    return settings.workshop_w9_enabled


async def _task(application_id: str, task: str) -> dict:
    worker = next(w for w, t, _ in EVENTS.values() if t == task)
    async with db.pool.connection() as conn:
        return await (await conn.execute(
            "insert into workshop_agent_tasks (application_id, worker, task) values (%s, %s, %s) "
            "on conflict (application_id, task) do update set updated_at = now() returning *",
            (application_id, worker, task))).fetchone()


async def _event(task_id, actor: str, kind: str, text: str | None, status: str | None = None, **fields) -> None:
    sets = {"status": status, **fields} if status else fields
    async with db.pool.connection() as conn:
        await conn.execute("insert into workshop_agent_events (task_id, actor, kind, summary) values (%s, %s, %s, %s)",
                           (task_id, actor, kind, text))
        if sets:
            cols = ", ".join(f"{k} = %s" for k in sets)  # keys are this module's own, never input
            await conn.execute(f"update workshop_agent_tasks set {cols}, updated_at = now() where id = %s", (*sets.values(), task_id))


@dataclass
class Tools:
    """What the Manager's graph may call. Each worker tool runs the product's own code once."""
    application_id: str
    delegate: Callable[[str, str], Awaitable[None]]
    read_screening: Callable[[], Awaitable[dict]]
    booking_link: Callable[[], Awaitable[str]]
    make_brief: Callable[[], Awaitable[Any]]


async def _read_screening(application_id: str) -> dict:
    app = await db.get_application(application_id)
    screen = app["screen"] or {}
    must = [i for i in (app["checklist"] or {}).get("items", []) if i.get("kind") == "must"]
    met = {r["item_id"] for r in screen.get("results", []) if r.get("status") == "met"}
    return {"name": ((screen.get("contact") or {}).get("name") or app["candidate_name"] or app["cv_filename"]),
            "lane": app["lane"], "skills": app["skills_score"], "must_met": sum(1 for m in must if m["id"] in met),
            "must_total": len(must), "error": app["ai_error"]}


async def _booking_link(application_id: str) -> str:
    app = await db.get_application(application_id)
    name = ((app["screen"] or {}).get("contact") or {}).get("name") or app["candidate_name"] or ""
    return calcom.booking_link(app["interview_link"], application_id, name.strip(), app["email"])


async def make_brief_tool(application_id: str):
    """The product's brief, once: also the fallback when the worker fails."""
    app = await db.get_application(application_id)
    try:
        data = await storage.download_cv(app["cv_path"])
    except Exception:
        log.exception("could not download the CV for application %s", application_id)
        return brief.BriefOutcome(None, "unreadable", "Could not read the stored file"), None
    with usage.tracked() as cb:
        outcome = await brief.make_brief(data, app["cv_mime"], Checklist.model_validate(app["checklist"]), app["screen"])
    return outcome, usage.totals(cb)


def _load_manager():
    """Fresh from disk on every event: a participant's edit counts without restarting anything."""
    path = Path(settings.workshop_ai_dir) / settings.workshop_manager
    spec = importlib.util.spec_from_file_location("workshop_manager", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_manager


def _valid(task: str, result: Any) -> bool:
    if task == "link_undangan":
        return isinstance(result, str) and result.startswith("https://")
    if task == "bahan_wawancara":  # an outcome with no brief (CV unreadable, checks failed) is not a result
        return isinstance(result, tuple) and isinstance(result[0], brief.BriefOutcome) and result[0].brief is not None
    return isinstance(result, str) and bool(result.strip())


def _why(e: BaseException) -> str:
    if isinstance(e, NotImplementedError):
        return "Kode latihan belum selesai (NotImplementedError). Lanjutkan di workshop-ai/agents/manager.py."
    if isinstance(e, asyncio.TimeoutError):
        return "Worker melewati batas waktu."
    return f"Worker gagal: {type(e).__name__}"  # the type only: a message can carry CV text


async def run(event: str, application_id: str) -> Any:
    """The worker's valid output, or None when the caller must use the product tool (recorded as failed)."""
    worker, task, seconds = EVENTS[event]
    row = await _task(application_id, task)
    if row["status"] == "selesai" and task == "link_undangan" and row["summary"]:
        return row["summary"]  # a resend: the invite's link is already made, never a second one

    async def delegate(w: str, t: str) -> None:
        await _event(row["id"], "manager", "delegated", f"{TASK_TEXT.get(t, t)} → {WORKER_TEXT.get(w, w)}", "bekerja")

    tools = Tools(application_id, delegate, lambda: _read_screening(application_id),
                  lambda: _booking_link(application_id), lambda: make_brief_tool(application_id))
    start = {"event": event, "application_id": application_id}
    if event == "booking_saved":  # team decision: the booking is not a Manager trigger; the waiting worker continues
        start |= {"worker": worker, "task": task}
        await _event(row["id"], "worker", "started", "Booking tersimpan: melanjutkan ke bahan wawancara", "bekerja")
    try:
        graph = _load_manager()(tools)
        final = await asyncio.wait_for(graph.ainvoke(start), seconds)
        result = (final or {}).get("result")
        if not _valid(task, result):
            raise ValueError("invalid worker output")
    except BaseException as e:  # noqa: BLE001 - also NotImplementedError and the timeout; never the caller's problem
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        log.warning("workshop worker %s/%s failed: %s", worker, task, type(e).__name__)
        await _event(row["id"], "worker", "failed", _why(e), "gagal")
        return None
    if task == "bahan_wawancara":
        return result  # recorded by done() once the questions are stored
    summary = result if isinstance(result, str) else "Bahan wawancara siap"
    await _event(row["id"], "worker", "completed", summary if task != "link_undangan" else "Link undangan dibuat", "selesai", summary=summary)
    return result


async def done(application_id: str, task: str, ok: bool) -> None:
    """After the pipeline stored the worker's brief: Selesai only with questions saved."""
    row = await _task(application_id, task)
    if ok:
        await _event(row["id"], "worker", "completed", "Bahan wawancara tersimpan", "selesai", summary="Bahan wawancara tersimpan")
    else:
        await _event(row["id"], "worker", "failed", "Bahan wawancara kosong, tidak tersimpan", "gagal")


async def fallback(application_id: str, task: str, ok: bool) -> None:
    row = await _task(application_id, task)
    await _event(row["id"], "app", "fallback", "Cadangan berhasil: alat produk dipakai" if ok else "Cadangan gagal",
                 fallback="berhasil" if ok else "gagal")


async def waiting_for_booking(application_id: str) -> None:
    """After the invite went out: the Penjadwal & Wawancara worker waits until W5 stores the booking."""
    row = await _task(application_id, "bahan_wawancara")
    if row["status"] == "menunggu":
        await _event(row["id"], "app", "started", "Menunggu kandidat memesan jadwal", "menunggu_booking")


def start_later(event: str, application_id: str) -> None:
    """For the screening summary: nothing waits on it, so it never slows the pipeline."""
    t = asyncio.create_task(run(event, application_id))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
