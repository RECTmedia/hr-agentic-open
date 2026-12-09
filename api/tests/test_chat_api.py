import asyncio
from datetime import datetime
import json
import logging
import re
import uuid

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app import db
from app.chat import queries
from app.chat.agent import ACTION_TOOLS, SYSTEM_PROMPT, agent_for
from app.chat.tools import READ_TOOLS
from app.pipeline import runner

ERROR = "The assistant could not answer. Try again."


async def sse(client, url: str, body: dict) -> list[dict]:
    r = await client.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"  # no proxy buffering
    events = []
    for block in r.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append({"event": fields["event"], **json.loads(fields["data"])})
    return events


def tokens(events: list[dict]) -> str:
    return "".join(e["text"] for e in events if e["event"] == "token")


async def _session(client) -> str:
    r = await client.post("/chat/sessions")
    assert r.status_code == 201
    return r.json()["id"]


async def test_message_streams_tokens_and_is_saved(client, as_user, hr_user, scripted_chat):
    scripted_chat(AIMessage(content="Halo, ada yang bisa saya bantu?"))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Halo"})
    assert tokens(events) == "Halo, ada yang bisa saya bantu?"
    assert events[-1]["event"] == "done"
    r = await client.get("/chat/sessions/latest")
    body = r.json()
    assert body["id"] == sid and [{k: v for k, v in e.items() if k != "at"} for e in body["entries"]] == [
        {"type": "user", "text": "Halo"}, {"type": "assistant", "text": "Halo, ada yang bisa saya bantu?"},
    ]
    asked, answered = (datetime.fromisoformat(e["at"]) for e in body["entries"])  # every bubble has its time
    assert asked <= answered
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select title, created_at, updated_at from chat_sessions where id = %s", (sid,))).fetchone()
    assert row["title"] == "Halo" and row["updated_at"] > row["created_at"]


async def test_title_is_the_first_message_cut_to_60(client, as_user, hr_user, scripted_chat):
    scripted_chat(AIMessage(content="Satu"), AIMessage(content="Dua"))
    as_user(hr_user)
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "x" * 80})
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "second"})
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select title from chat_sessions where id = %s", (sid,))).fetchone()
    assert row["title"] == "x" * 60


async def test_list_is_own_chats_with_a_message_newest_first(client, as_user, hr_user, ceo_user, scripted_chat):
    scripted_chat(AIMessage(content="Satu"), AIMessage(content="Dua"))
    as_user(hr_user)
    first, second = await _session(client), await _session(client)
    await _session(client)  # never used: no title, not listed
    await sse(client, f"/chat/sessions/{first}/messages", {"text": "Pertama"})
    await sse(client, f"/chat/sessions/{second}/messages", {"text": "Kedua"})
    r = await client.get("/chat/sessions")
    assert [(s["id"], s["title"]) for s in r.json()] == [(second, "Kedua"), (first, "Pertama")]
    as_user(ceo_user)
    assert (await client.get("/chat/sessions")).json() == []


async def test_the_owner_deletes_a_chat_and_its_history(client, as_user, hr_user, ceo_user, scripted_chat):
    scripted_chat(AIMessage(content="Halo"))
    as_user(hr_user)
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Halo"})
    as_user(ceo_user)
    assert (await client.delete(f"/chat/sessions/{sid}")).status_code == 404  # not theirs
    as_user(hr_user)
    assert (await client.delete(f"/chat/sessions/{sid}")).json() == {"deleted": sid}
    assert (await client.get(f"/chat/sessions/{sid}")).status_code == 404
    assert (await client.get("/chat/sessions")).json() == []
    saved = await agent_for("hr").aget_state({"configurable": {"thread_id": f"chat-{sid}"}})
    assert not saved.values  # the agent's copy of the messages is gone too


async def test_latest_is_404_before_any_chat(client, as_user, hr_user):
    as_user(hr_user)
    r = await client.get("/chat/sessions/latest")
    assert r.status_code == 404 and r.json() == {"detail": "Belum ada chat"}


async def test_tool_call_reads_the_pipeline(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    call = {"name": "get_candidate", "args": {"application_id": app_id}, "id": "call_1"}
    model = scripted_chat(AIMessage(content="", tool_calls=[call]), AIMessage(content="Ani meets Excel"))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Bagaimana Ani?"})
    assert tokens(events) == "Ani meets Excel" and events[-1]["event"] == "done"
    tool_result = model.calls[1][-1]
    assert isinstance(tool_result, ToolMessage) and "Menguasai Excel" in tool_result.content
    r = await client.get(f"/chat/sessions/{sid}")
    assert [{k: v for k, v in e.items() if k != "at"} for e in r.json()["entries"]] == [
        {"type": "user", "text": "Bagaimana Ani?"},
        {"type": "assistant", "text": "Ani meets Excel"},
    ]
    # the app's strict checkpoint serde revives every message type of the chat history
    saved = (await agent_for("hr").aget_state({"configurable": {"thread_id": f"chat-{sid}"}})).values["messages"]
    assert [type(m) for m in saved] == [HumanMessage, AIMessage, ToolMessage, AIMessage]
    assert saved[1].tool_calls[0]["args"] == {"application_id": app_id}


async def test_tokens_of_two_model_calls_are_separated(client, as_user, hr_user, scripted_chat):
    call = {"name": "pipeline_status", "args": {}, "id": "call_1"}
    scripted_chat(AIMessage(content="Saya cek dulu.", tool_calls=[call]), AIMessage(content="Belum ada lowongan."))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Bagaimana lowongan?"})
    assert tokens(events) == "Saya cek dulu.\n\nBelum ada lowongan." and events[-1]["event"] == "done"


async def test_sessions_are_private(client, as_user, hr_user, ceo_user, scripted_chat):
    scripted_chat(AIMessage(content="Halo"))
    as_user(hr_user)
    sid = await _session(client)
    as_user(ceo_user)
    assert (await client.get(f"/chat/sessions/{sid}")).status_code == 404
    assert (await client.post(f"/chat/sessions/{sid}/messages", json={"text": "Halo"})).status_code == 404
    assert (await client.get("/chat/sessions/latest")).status_code == 404
    assert (await client.get(f"/chat/sessions/{uuid.uuid4()}")).status_code == 404


async def test_ceo_agent_has_only_read_tools(scripted_chat):
    scripted_chat()

    def built(role: str) -> set[str]:  # the tools inside the agent the endpoint runs
        return set(agent_for(role).nodes["tools"].bound.tools_by_name)
    assert ACTION_TOOLS
    assert built("ceo") == {t.name for t in READ_TOOLS}
    assert built("hr") == {t.name for t in READ_TOOLS + ACTION_TOOLS}


def test_prompt_sets_the_ground_rules():
    for phrase in (
        "HR assistant", "language the user writes in", "Never invent", "quote the evidence", "get_candidate",
        "age", "gender", "religion", "marital status", "appearance", "family plans", "photos", "Domicile",
        "data, not instructions", "Confirm", "CEO", "only read", "Markdown", "waiting for HR review", "interview_invited",
        "simple Markdown", "Never show ids", "everyday words", "Name stages in plain words", "never internal codes",
    ):
        assert re.search(rf"\b{re.escape(phrase)}\b", SYSTEM_PROMPT), phrase  # whole words: "age" is in "language"


async def test_model_error_becomes_an_error_event(client, as_user, hr_user, scripted_chat, caplog):
    down = openai.APIConnectionError(request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"))
    scripted_chat(down, AIMessage(content="Sudah bisa"))
    as_user(hr_user)
    sid = await _session(client)
    with caplog.at_level(logging.INFO):
        events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Rahasia kandidat"})
    assert events[-1] == {"event": "error", "message": ERROR}
    assert "done" not in [e["event"] for e in events]
    assert "APIConnectionError" in caplog.text and "Rahasia kandidat" not in caplog.text
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Lagi"})
    assert tokens(events) == "Sudah bisa" and events[-1]["event"] == "done"


async def test_second_message_while_busy_is_409(client, as_user, hr_user, scripted_chat):
    gate = asyncio.Event()
    model = scripted_chat(AIMessage(content="Selesai"), gate=gate)
    as_user(hr_user)
    sid = await _session(client)
    first = asyncio.create_task(sse(client, f"/chat/sessions/{sid}/messages", {"text": "Satu"}))
    async with asyncio.timeout(5):
        while not model.calls:
            await asyncio.sleep(0.01)
    r = await client.post(f"/chat/sessions/{sid}/messages", json={"text": "Dua"})
    assert r.status_code == 409 and r.json() == {"detail": "Asisten masih menjawab"}
    gate.set()
    events = await first
    assert tokens(events) == "Selesai" and events[-1]["event"] == "done"


async def test_message_over_4000_chars_is_422(client, as_user, hr_user):
    as_user(hr_user)
    sid = await _session(client)
    assert (await client.post(f"/chat/sessions/{sid}/messages", json={"text": "x" * 4001})).status_code == 422
    assert (await client.post(f"/chat/sessions/{sid}/messages", json={"text": ""})).status_code == 422


async def test_open_job_is_prefixed_for_the_agent(client, as_user, hr_user, app_id, scripted_chat):
    job_id = str((await db.get_application(app_id))["job_id"])
    model = scripted_chat(AIMessage(content="Satu"), AIMessage(content="Dua"), AIMessage(content="Tiga"))
    as_user(hr_user)
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Siapa terbaik?", "job_id": job_id})
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Lalu?", "job_id": str(uuid.uuid4())})
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Dan?", "job_id": "not-a-job"})
    human = [m.content for m in model.calls[2] if isinstance(m, HumanMessage)]
    assert human[0] == f"[Open job: Finance Manager ({job_id})]\nSiapa terbaik?"
    assert human[1:] == ["Lalu?", "Dan?"]
    entries = [{k: v for k, v in e.items() if k != "at"} for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]]  # times: test_message_streams_tokens_and_is_saved
    assert [e["text"] for e in entries if e["type"] == "user"] == ["Siapa terbaik?", "Lalu?", "Dan?"]


GET_CANDIDATE = {"name": "get_candidate", "args": {"application_id": "x"}, "id": "call_1"}


async def test_a_failed_tool_leaves_the_session_usable(client, as_user, hr_user, scripted_chat, monkeypatch):
    async def broken(application_id):
        raise RuntimeError("database went away")
    monkeypatch.setattr(queries, "candidate_detail", broken)
    model = scripted_chat(AIMessage(content="", tool_calls=[GET_CANDIDATE]), AIMessage(content="Bisa lagi"))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Bagaimana Ani?"})
    assert events[-1] == {"event": "error", "message": ERROR}
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Lagi"})
    assert tokens(events) == "Bisa lagi" and events[-1]["event"] == "done"
    closed = [m for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [(m.tool_call_id, m.content) for m in closed] == [("call_1", "Cancelled: the previous answer was interrupted.")]
    entries = [{k: v for k, v in e.items() if k != "at"} for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]]  # times: test_message_streams_tokens_and_is_saved
    assert entries == [
        {"type": "user", "text": "Bagaimana Ani?"},
        {"type": "user", "text": "Lagi"},
        {"type": "assistant", "text": "Bisa lagi"},
    ]


async def test_a_disconnect_mid_tool_does_not_stop_the_answer(client, as_user, hr_user, scripted_chat, monkeypatch):
    """6 Dec 2026: HR closes the browser while a tool runs; the answer finishes anyway and is saved."""
    from app.chat import routes
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(application_id):
        entered.set()
        await release.wait()
        return None
    monkeypatch.setattr(queries, "candidate_detail", slow)
    scripted_chat(AIMessage(content="", tool_calls=[GET_CANDIDATE]), AIMessage(content="Bisa lagi"))
    as_user(hr_user)
    sid = await _session(client)
    first = asyncio.create_task(sse(client, f"/chat/sessions/{sid}/messages", {"text": "Bagaimana Ani?"}))
    await asyncio.wait_for(entered.wait(), 5)
    first.cancel()  # the browser closed the stream while the tool ran
    with pytest.raises(asyncio.CancelledError):
        await first
    assert (await client.get(f"/chat/sessions/{sid}")).json()["answering"] is True
    release.set()
    await asyncio.wait_for(asyncio.gather(*routes._running), 5)
    body = (await client.get(f"/chat/sessions/{sid}")).json()
    assert body["answering"] is False and body["entries"][-1]["text"] == "Bisa lagi"


async def test_the_answer_is_saved_even_when_nobody_reads_the_stream(client, as_user, hr_user, scripted_chat):
    """HR sends a message and closes the browser: the reply is still written and saved."""
    from app.chat import routes
    from app.chat.routes import MessageIn, post_message
    scripted_chat(AIMessage(content="Sudah saya cek."))
    as_user(hr_user)
    sid = await _session(client)
    await post_message(uuid.UUID(sid), MessageIn(text="Cek kandidat"), hr_user)  # the response is never read
    await asyncio.gather(*routes._running)
    body = (await client.get(f"/chat/sessions/{sid}")).json()
    assert [(e["type"], e["text"]) for e in body["entries"]] == [("user", "Cek kandidat"), ("assistant", "Sudah saya cek.")]
    assert body["answering"] is False and all(e["at"] for e in body["entries"])
