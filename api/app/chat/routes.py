import asyncio
from datetime import datetime, timezone
import json
import logging
import re
from collections import defaultdict
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field

from app import db, storage
from app.auth import User, current_user, require_hr
from app.chat import actions, agent
from app.chat.agent import ChatContext
from app.chat.queries import is_uuid

log = logging.getLogger(__name__)

router = APIRouter(prefix="/chat")

ERROR_MESSAGE = "The assistant could not answer. Try again."
INTERRUPTED = "Cancelled: the previous answer was interrupted."
_OPEN_JOB = re.compile(r"^\[Open job: .*? \([0-9a-f-]{36}\)\]\n")
# shortcut: in-process lock, assumes one uvicorn worker; move to pg_advisory_lock if the API ever scales out
_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    job_id: str | None = None


def _cfg(session_id: str) -> dict:
    return {"configurable": {"thread_id": f"chat-{session_id}"}}


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _own_session(session_id: UUID, user: User) -> str:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id from chat_sessions where id = %s and user_id = %s", (str(session_id), user.id)
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(404, "Chat tidak ditemukan")
    return row["id"]


def _tool_json(m: ToolMessage) -> dict:
    """A tool's JSON answer. Plain-text answers (and ones that are not an object) give {}."""
    try:
        data = json.loads(m.text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _card_ids(out: dict) -> list[str]:
    """A tool makes one card ({"pending_action_id"}) or several ({"cards": [...]})."""
    if card_id := out.get("pending_action_id"):
        return [card_id]
    return [c["pending_action_id"] for c in out.get("cards", []) if isinstance(c, dict) and c.get("pending_action_id")]


async def _times(session_id: str) -> dict[str, str]:
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select message_times from chat_sessions where id = %s", (session_id,))).fetchone()
    return (row or {}).get("message_times") or {}


async def _stamp(session_id: str, times: dict[str, str]) -> None:
    async with db.pool.connection() as conn:
        await conn.execute("update chat_sessions set message_times = message_times || %s where id = %s", (Jsonb(times), session_id))


async def _entries(session_id: str, user: User) -> list[dict]:
    # Tool messages (and the empty AI messages that call tools) are not shown, except the cards and reports.
    # "at": when the message was written (None for chats from before times were kept).
    state = await agent.agent_for(user.role).aget_state(_cfg(session_id))
    times = await _times(session_id)
    entries = []
    for m in state.values.get("messages", []):
        at = times.get(m.id or "")
        if isinstance(m, HumanMessage):
            if m.text.startswith(CARD_NOTE):  # the system's notice after Jalankan / Abaikan, not HR's words
                continue
            entries.append({"type": "user", "text": _OPEN_JOB.sub("", m.text, count=1), "at": at})
        elif isinstance(m, AIMessage) and m.text:
            entries.append({"type": "assistant", "text": m.text, "at": at})
        elif isinstance(m, ToolMessage):
            out = _tool_json(m)
            if ids := _card_ids(out):
                for card_id in ids:
                    if card := await actions.get_card(card_id, user.id):
                        entries.append({"type": "card", "card": card, "at": at})
            elif out.get("report"):
                entries.append({"type": "report", "report": out["report"], "at": at})
    return entries


@router.post("/sessions", status_code=201)
async def new_session(user: User = Depends(current_user)):
    async with db.pool.connection() as conn:
        cur = await conn.execute("insert into chat_sessions (user_id) values (%s) returning id::text as id", (user.id,))
        return await cur.fetchone()


# The sidebar's recent chats: only ones with a message (the title is the first message).
@router.get("/sessions")
async def list_sessions(user: User = Depends(current_user)):
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id, title, updated_at from chat_sessions"
            " where user_id = %s and title is not null order by updated_at desc limit 20",
            (user.id,),
        )
        return await cur.fetchall()


# Before /sessions/{session_id}, or "latest" would be matched as an id.
@router.get("/sessions/latest")
async def latest_session(user: User = Depends(current_user)):
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id from chat_sessions where user_id = %s order by updated_at desc limit 1", (user.id,)
        )
        row = await cur.fetchone()
    if row is None:
        raise HTTPException(404, "Belum ada chat")
    return {"id": row["id"], "entries": await _entries(row["id"], user), "answering": _locks[row["id"]].locked()}


@router.get("/sessions/{session_id}")
async def get_session(session_id: UUID, user: User = Depends(current_user)):
    sid = await _own_session(session_id, user)
    # answering: a reply is still being written (HR closed the page mid-answer, or another tab asked)
    return {"id": sid, "entries": await _entries(sid, user), "answering": _locks[sid].locked()}


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: UUID, user: User = Depends(current_user)):
    """The owner deletes a chat: its messages (the agent's saved history) and its cards that were never confirmed go
    with it. What a confirmed card already did stays done."""
    sid = await _own_session(session_id, user)
    if _locks[sid].locked():
        raise HTTPException(409, "Asisten masih menjawab; tunggu sampai selesai")
    if agent._saver:  # the checkpointer the agents were built with
        await agent._saver[0].adelete_thread(_cfg(sid)["configurable"]["thread_id"])
    async with db.pool.connection() as conn:
        await conn.execute("delete from chat_sessions where id = %s", (sid,))  # its pending_actions cascade
    _locks.pop(sid, None)
    return {"deleted": sid}


def _close_tool_calls(history: list[BaseMessage]) -> list[ToolMessage]:
    """Answers for the tool calls a stopped run (a disconnect, a tool that raised) left open. The provider rejects a
    history with an unanswered tool call, so without these every later message in the session would fail."""
    last_ai = next((m for m in reversed(history) if isinstance(m, AIMessage)), None)
    answered = {m.tool_call_id for m in history if isinstance(m, ToolMessage)}
    return [
        ToolMessage(INTERRUPTED, tool_call_id=tc["id"], name=tc["name"])
        for tc in (last_ai.tool_calls if last_ai else [])
        if tc["id"] not in answered
    ]


async def _answer(sid: str, user: User, text: str):
    async with _locks[sid]:
        asked = _now()
        stamps: dict[str, str] = {}  # message id -> when the agent wrote it, taken as each model call finishes
        graph = None
        try:
            graph = agent.agent_for(user.role)
            history = (await graph.aget_state(_cfg(sid))).values.get("messages", [])
            last_id = None  # the model call the last token came from
            # The open call is the last AI message, so the reducer appends these right after it, before the question.
            async for mode, chunk in graph.astream(
                {"messages": [*_close_tool_calls(history), HumanMessage(text)]},
                {**_cfg(sid), "recursion_limit": 25},
                context=ChatContext(user_id=user.id, role=user.role, session_id=sid),
                stream_mode=["messages", "updates"],
            ):
                if mode == "updates":
                    for m in (chunk.get("model") or {}).get("messages", []):
                        if m.id:
                            stamps[m.id] = _now()
                    for m in (chunk.get("tools") or {}).get("messages", []):
                        out = _tool_json(m)
                        if ids := _card_ids(out):
                            for card_id in ids:
                                if card := await actions.get_card(card_id, user.id):
                                    yield _event("card", card)
                        elif out.get("report"):
                            yield _event("report", out["report"])
                    continue
                message, meta = chunk
                # only the agent's own model: an LLM called inside a tool must not leak into the reply
                if isinstance(message, AIMessageChunk) and message.text and meta.get("langgraph_node") == "model":
                    if last_id is not None and message.id != last_id:  # a new model call, e.g. after a tool
                        yield _event("token", {"text": "\n\n"})
                    last_id = message.id
                    yield _event("token", {"text": message.text})
            # before "done": the client may hang up as soon as it reads it, and the stream stops there
            await _stamp_new(sid, graph, asked, stamps)
            yield _event("done", {})
        except HTTPException as e:  # e.g. no AI key yet: say what HR can do about it
            yield _event("error", {"message": e.detail})
        except Exception as e:
            log.error("Chat answer failed: %s", type(e).__name__)  # never the text: it can hold candidate data
            if graph is not None:  # what the turn saved before it failed still gets its time
                await _stamp_new(sid, graph, asked, stamps)
            yield _event("error", {"message": ERROR_MESSAGE})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _stamp_new(sid: str, graph, asked: str, stamps: dict[str, str]) -> None:
    """Every message of this turn gets a time: the question when it was asked, the agent's messages when they were
    written (tool answers, which carry no id until saved: when the turn ended). A failure only loses the times."""
    try:
        known = await _times(sid)
        end = _now()
        new = {
            m.id: asked if isinstance(m, HumanMessage) else stamps.get(m.id, end)
            for m in (await graph.aget_state(_cfg(sid))).values.get("messages", [])
            if m.id and m.id not in known
        }
        if new:
            await _stamp(sid, new)
    except Exception as e:
        log.warning("Chat message times not saved: %s", type(e).__name__)


@router.post("/sessions/{session_id}/messages")
async def post_message(session_id: UUID, body: MessageIn, user: User = Depends(current_user)):
    sid = await _own_session(session_id, user)
    # shortcut: two posts at the same instant can both pass this check; the second waits on the lock (runs never
    # overlap). Make check-and-acquire atomic if a 409 for that case ever matters.
    if _locks[sid].locked():
        raise HTTPException(409, "Asisten masih menjawab")
    text = body.text
    job = await db.get_job(body.job_id) if body.job_id and is_uuid(body.job_id) else None
    if job:
        text = f"[Open job: {job['title']} ({job['id']})]\n{text}"
    async with db.pool.connection() as conn:
        await conn.execute(
            "update chat_sessions set title = coalesce(title, left(%s, 60)), updated_at = now() where id = %s",
            (body.text, sid),
        )
    # The answer runs on its own: a browser that closes (or a dropped connection) only stops the relay, and the reply
    # is still written and saved. HR sees it when they come back (the chat says it is still answering until then).
    events: asyncio.Queue[str | None] = asyncio.Queue()
    task = asyncio.create_task(_run(sid, user, text, events))
    _running.add(task)
    task.add_done_callback(_running.discard)

    async def relay():
        while (event := await events.get()) is not None:
            yield event
    return StreamingResponse(
        relay(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},  # a reverse proxy must not buffer tokens
    )


# shortcut: in-process like _locks (one uvicorn worker); an API restart still drops an answer in flight
_running: set[asyncio.Task] = set()  # held so a running answer is not garbage-collected


async def _run(sid: str, user: User, text: str, events: asyncio.Queue) -> None:
    try:
        async for event in _answer(sid, user, text):
            events.put_nowait(event)  # unbounded: nobody may be reading any more
    finally:
        events.put_nowait(None)


@router.post("/sessions/{session_id}/files")
async def stage_files(session_id: UUID, request: Request, user: User = Depends(require_hr)):
    """Stores CVs HR attached to the chat; nothing is screened until HR confirms the card the assistant prepares."""
    from app.main import MAX_CV_FILES, _read_cv, _uploaded  # main includes the chat router, so import it late

    sid = await _own_session(session_id, user)
    async with request.form(max_files=MAX_CV_FILES + 1, max_fields=10) as form:
        uploaded = _uploaded(form, "files")
        if len(uploaded) > MAX_CV_FILES:
            raise HTTPException(413, f"Paling banyak {MAX_CV_FILES} file per unggahan")
        staged, rejected = [], []
        for f in uploaded:
            name = f.filename or ""
            data, mime, reason = await _read_cv(f)
            if reason is None:
                path = f"chat/{sid}/{uuid4().hex}"
                try:
                    await storage.upload_cv(path, data, mime)
                except Exception:  # one bad file must not hide the files already staged
                    log.error("Could not stage a chat CV")
                    reason = "Unggahan gagal"
            if reason:
                rejected.append({"filename": name, "reason": reason})
            else:
                staged.append({"file_id": path, "filename": name})
    return {"files": staged, "rejected": rejected}


# require_hr first: the CEO gets 403, and anyone but the card's owner gets 404.
class ConfirmIn(BaseModel):
    excluded_item_ids: list[str] = Field(default_factory=list, max_length=100)


@router.post("/actions/{card_id}/confirm")
async def confirm_card(card_id: UUID, body: ConfirmIn | None = None, user: User = Depends(require_hr)):
    card = await actions.confirm(str(card_id), user, body.excluded_item_ids if body else None)
    if card["status"] in ("done", "failed"):
        await _tell_agent(str(card_id), user, card)
    return card


@router.post("/actions/{card_id}/cancel")
async def cancel_card(card_id: UUID, user: User = Depends(require_hr)):
    card = await actions.cancel(str(card_id), user)
    if card["status"] == "cancelled" and not (card.get("result") or {}).get("error"):  # not one a newer card replaced
        await _tell_agent(str(card_id), user, card)
    return card


# 6 Dec 2026: after Jalankan or Abaikan the agent hears how it went and answers in the chat (the result, the next
# step). The notice is a message the chat never shows as HR's.
CARD_NOTE = "[Hasil kartu]"


def _card_note(card: dict) -> str:
    if card["status"] == "cancelled":
        return f"{CARD_NOTE} HR menekan Abaikan pada kartu: {card['summary']}"
    result = card.get("result") or {}
    note = f"{CARD_NOTE} HR menekan Jalankan pada kartu: {card['summary']}"
    if card["status"] == "failed":
        return f"{note}. Gagal: {result.get('error') or 'terjadi kesalahan'}"
    skipped = result.get("skipped") or []
    note += f". Berhasil: {len(result.get('done') or [])}; dilewati: {len(skipped)}"
    if skipped:
        note += " (" + "; ".join(f"{s.get('label')}: {s.get('reason')}" for s in skipped[:5]) + ")"
    return note + (f". Tautan: {result['link']}" if result.get("link") else "")


async def _tell_agent(card_id: str, user: User, card: dict) -> None:
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "select session_id::text as sid from pending_actions where id = %s", (card_id,))).fetchone()
    if not row or not row["sid"]:  # a morning card (Beranda) has no chat to answer in
        return
    task = asyncio.create_task(_run(row["sid"], user, _card_note(card), asyncio.Queue()))
    _running.add(task)
    task.add_done_callback(_running.discard)
