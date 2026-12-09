"""Preview cards: action tools only write a pending_actions row; Confirm runs it through the board's code."""
import asyncio
import json
import logging
import uuid
from datetime import date

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, ToolMessage
from psycopg.types.json import Jsonb

from app import db, main, storage
from app.ai import checklist as checklist_mod
from app.chat import actions, agent as chat_agent, queries, tools
from app.pipeline import runner
from tests.conftest import _make_user, _open_job, _screen, _wipe, stage_path, to_invited
from tests.test_chat_api import _session, sse, tokens


def _call(name: str, args: dict, call_id: str = "call_1") -> dict:
    return {"name": name, "args": args, "id": call_id}


async def _card(client, scripted_chat, call: dict) -> tuple[str, list[dict], dict]:
    """Posts a message the scripted model answers by calling `call`; returns the session, events and card."""
    scripted_chat(AIMessage(content="", tool_calls=[call]), AIMessage(content="Press Confirm to reject."))
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Tolak dia"})
    [card] = [{k: v for k, v in e.items() if k != "event"} for e in events if e["event"] == "card"]
    return sid, events, card


def _reject(*app_ids: str) -> dict:
    return _call("bulk_reject", {"application_ids": list(app_ids)})


async def _failing(app_id: str, reason: str = "m1") -> None:
    """As if screening found must-have `reason` not met: the lane bulk reject accepts."""
    async with db.pool.connection() as conn:
        await conn.execute(
            "update applications set lane = 'belum_memenuhi', lane_reasons = %s where id = %s", (Jsonb([reason]), app_id)
        )


async def _count(table: str) -> int:
    async with db.pool.connection() as conn:
        return (await (await conn.execute(f"select count(*) as n from {table}")).fetchone())["n"]


async def _confirm(client, card_id: str):
    return await client.post(f"/chat/actions/{card_id}/confirm")


async def _rows_of(sql: str) -> list[dict]:
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql)).fetchall()


async def _by_user(app_id: str, to_stage: str) -> list[str]:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select by_user::text from stage_events where application_id = %s and to_stage = %s", (app_id, to_stage)
        )
        return [r["by_user"] for r in await cur.fetchall()]


async def _stale_invite(app_id: str, by: str) -> None:
    """Invited 3 days ago and not booked: chase_followups picks it."""
    await runner.run_screening(app_id)
    await _failing(app_id)
    await to_invited(app_id, by)  # sends the first invite
    async with db.pool.connection() as conn:
        await conn.execute(
            "update stage_events set at = now() - interval '3 days' where application_id = %s and to_stage = 'interview_invited'",
            (app_id,),
        )


@pytest.fixture
def other_hr():
    auth, user = _make_user("hr")
    yield user
    _wipe()
    auth.delete_user(user.id)


async def test_action_tool_only_writes_a_card(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    stage, path = (await db.get_application(app_id))["stage"], await stage_path(app_id)
    as_user(hr_user)
    sid, events, card = await _card(client, scripted_chat, _reject(app_id))
    assert card == {
        "id": card["id"], "kind": "reject", "summary": "Tolak 1 kandidat untuk Finance Manager? Tidak terpenuhi: Menguasai Excel",
        "items": [{"id": app_id, "label": "Ani · Finance Manager"}],
        "examples": [{"id": app_id, "label": "Ani", "reason": "Menguasai Excel", "evidence": "Menguasai Excel"}],
        "status": "pending", "result": None,
    }
    assert tokens(events) == "Press Confirm to reject." and events[-1]["event"] == "done"
    assert (await db.get_application(app_id))["stage"] == stage and await stage_path(app_id) == path
    assert await _count("pending_actions") == 1
    entries = [{k: v for k, v in e.items() if k != "at"} for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]]  # times: test_message_streams_tokens_and_is_saved
    assert entries == [
        {"type": "user", "text": "Tolak dia"},
        {"type": "card", "card": card},
        {"type": "assistant", "text": "Press Confirm to reject."},
    ]


async def test_confirm_rejects_through_the_board_path(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    sid, _, card = await _card(client, scripted_chat, _reject(app_id))
    r = await _confirm(client, card["id"])
    assert r.status_code == 200
    assert r.json() == {**card, "status": "done", "result": {"done": [app_id], "skipped": []}}
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert await _by_user(app_id, "rejected_pending") == [hr_user.id]
    entries = [{k: v for k, v in e.items() if k != "at"} for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]]  # times: test_message_streams_tokens_and_is_saved
    assert entries[1] == {"type": "card", "card": r.json()}  # the entry shows the card as it is now


async def test_confirm_twice_runs_once(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    first, second = await _confirm(client, card["id"]), await _confirm(client, card["id"])
    assert second.status_code == 200 and second.json() == first.json() and first.json()["status"] == "done"
    assert len(await _by_user(app_id, "rejected_pending")) == 1


@pytest.mark.parametrize("tool", ["bulk_reject", "chase_followups"])
async def test_overlapping_confirms_run_once_and_both_get_the_result(
    client, as_user, hr_user, app_id, scripted_chat, sent_invites, monkeypatch, tool
):
    if tool == "bulk_reject":
        await runner.run_screening(app_id)
        await _failing(app_id)
        call = _reject(app_id)
    else:
        await _stale_invite(app_id, hr_user.id)
        call = _call("chase_followups", {"job_id": None})
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, call)
    invites = len(sent_invites)
    # The first confirm's executor waits until the second has seen the card "running", so the two really overlap.
    seen_running, real_apply, real_get = asyncio.Event(), main.apply_action, actions.get_card

    async def slow_apply(*args):
        await seen_running.wait()
        await real_apply(*args)

    async def watching_get(card_id, user_id):
        found = await real_get(card_id, user_id)
        if found and found["status"] == "running":
            seen_running.set()
        return found
    monkeypatch.setattr(main, "apply_action", slow_apply)
    monkeypatch.setattr(actions, "get_card", watching_get)
    monkeypatch.setattr(actions, "POLL_EVERY", 0.01)
    first, second = await asyncio.wait_for(asyncio.gather(_confirm(client, card["id"]), _confirm(client, card["id"])), 10)
    assert first.json()["status"] == "done" and second.json() == first.json()
    assert first.json()["result"] == {"done": [app_id], "skipped": []}
    if tool == "bulk_reject":
        assert len(await _by_user(app_id, "rejected_pending")) == 1
    else:
        assert len(sent_invites) == invites + 1


async def test_a_card_still_running_after_the_wait_is_returned_as_is(client, as_user, hr_user, app_id, scripted_chat, monkeypatch):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    async with db.pool.connection() as conn:  # as if another confirm were stuck in its executor
        await conn.execute("update pending_actions set status = 'running' where id = %s", (card["id"],))
    monkeypatch.setattr(actions, "POLL_EVERY", 0.01)
    monkeypatch.setattr(actions, "POLL_FOR", 0.05)
    r = await _confirm(client, card["id"])
    assert r.status_code == 200 and r.json()["status"] == "running"


async def test_confirm_skips_items_that_moved(client, as_user, hr_user, two_app_ids, scripted_chat):
    moved, other = two_app_ids
    for a in two_app_ids:
        await runner.run_screening(a)
        await _failing(a)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(moved, other))
    assert card["summary"].startswith("Tolak 2 kandidat untuk Finance Manager?")
    await runner.resume(moved, "reject", hr_user.id)  # rejected on the board before Confirm
    r = await _confirm(client, card["id"])
    assert r.json()["status"] == "done"
    assert r.json()["result"] == {
        "done": [other],
        "skipped": [{"id": moved, "label": "Ani · Finance Manager", "reason": "Sudah tidak lagi menunggu tinjauan dengan syarat wajib yang gagal"}],
    }
    assert (await db.get_application(other))["stage"] == "rejected_pending"


@pytest.mark.parametrize(
    "error, shown", [(RuntimeError("db down"), "Terjadi kesalahan"), (HTTPException(502, "Email down"), "Email down")]
)
async def test_an_executor_that_raises_fails_the_card(client, as_user, hr_user, app_id, scripted_chat, monkeypatch, caplog, error, shown):
    async def broken(payload, user):
        raise error
    monkeypatch.setitem(actions.EXECUTORS, "reject", broken)
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    with caplog.at_level(logging.INFO):
        r = await _confirm(client, card["id"])
    assert r.status_code == 200 and r.json() == {**card, "status": "failed", "result": {"error": shown}}
    # the type only: an exception's message or traceback can hold candidate data
    assert type(error).__name__ in caplog.text and str(error) not in caplog.text and "Traceback" not in caplog.text
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select decided_at from pending_actions where id = %s", (card["id"],))).fetchone()
    assert row["decided_at"] is not None


async def test_only_the_owner_hr_can_confirm(client, as_user, hr_user, ceo_user, other_hr, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    for verb in ("confirm", "cancel"):
        as_user(ceo_user)
        r = await client.post(f"/chat/actions/{card['id']}/{verb}")
        assert r.status_code == 403 and r.json() == {"detail": "Khusus HR"}
        as_user(other_hr)
        assert (await client.post(f"/chat/actions/{card['id']}/{verb}")).status_code == 404
        assert (await client.post(f"/chat/actions/{uuid.uuid4()}/{verb}")).status_code == 404
    assert (await actions.get_card(card["id"], hr_user.id))["status"] == "pending"
    assert await actions.get_card(card["id"], other_hr.id) is None


async def _morning_card(app_id: str, run_date: date) -> dict:
    """A card the morning run left: no session, no owner, tied to that day's agent_runs row."""
    async with db.pool.connection() as conn:
        await conn.execute("insert into agent_runs (run_date) values (%s) on conflict do nothing", (run_date,))
    ctx = chat_agent.ChatContext(role="hr", agent_run_date=run_date)
    return await actions.create_card(ctx, "reject", "Reject 1", {"reason": "below the bar"}, [{"id": app_id, "label": "A"}])


async def test_any_hr_confirms_a_morning_card_ceo_cannot(client, as_user, hr_user, ceo_user, other_hr, app_id):
    await runner.run_screening(app_id)
    await _failing(app_id)
    card = await _morning_card(app_id, date(2026, 12, 3))
    [row] = await _rows_of(f"select session_id, created_by, agent_run_date from pending_actions where id = '{card['id']}'")
    assert row == {"session_id": None, "created_by": None, "agent_run_date": date(2026, 12, 3)}
    as_user(ceo_user)
    for verb in ("confirm", "cancel"):
        r = await client.post(f"/chat/actions/{card['id']}/{verb}")
        assert r.status_code == 403 and r.json() == {"detail": "Khusus HR"}
    as_user(other_hr)
    r = await _confirm(client, card["id"])
    assert r.status_code == 200 and r.json() == {**card, "status": "done", "result": {"done": [app_id], "skipped": []}}
    assert await _by_user(app_id, "rejected_pending") == [other_hr.id]  # the confirming HR is recorded
    as_user(hr_user)  # a second HR finds it already done and runs nothing
    assert (await _confirm(client, card["id"])).json()["status"] == "done"
    assert await _by_user(app_id, "rejected_pending") == [other_hr.id]


async def test_any_hr_can_cancel_a_morning_card(client, as_user, hr_user, app_id):
    card = await _morning_card(app_id, date(2026, 12, 3))
    as_user(hr_user)
    r = await client.post(f"/chat/actions/{card['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


async def test_chat_cards_stay_owner_only(client, as_user, hr_user, other_hr, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    assert await actions.get_card(card["id"], other_hr.id) is None
    as_user(other_hr)
    assert (await _confirm(client, card["id"])).status_code == 404
    assert (await actions.get_card(card["id"], hr_user.id))["status"] == "pending"


async def test_morning_cards_lists_a_runs_cards(app_id):
    day = date(2026, 12, 3)
    first, second = await _morning_card(app_id, day), await _morning_card(app_id, day)
    await _morning_card(app_id, date(2026, 12, 2))
    assert await actions.morning_cards(day) == [second, first]
    assert await actions.morning_cards(date(2026, 12, 1)) == []


async def test_cancel_leaves_everything(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    stage = (await db.get_application(app_id))["stage"]
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(app_id))
    r = await client.post(f"/chat/actions/{card['id']}/cancel")
    assert r.status_code == 200 and r.json() == {**card, "status": "cancelled"}
    assert (await _confirm(client, card["id"])).json() == r.json()
    assert (await client.post(f"/chat/actions/{card['id']}/cancel")).json() == r.json()
    assert (await db.get_application(app_id))["stage"] == stage


async def test_chase_followups_resends_links(client, as_user, hr_user, app_id, scripted_chat, sent_invites):
    await _stale_invite(app_id, hr_user.id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _call("chase_followups", {"job_id": None}))
    assert card["kind"] == "resend_invite" and card["summary"] == "Kirim ulang link pemesanan jadwal ke 1 kandidat?"
    assert card["items"] == [{"id": app_id, "label": "Ani · Finance Manager"}]
    r = await _confirm(client, card["id"])
    assert r.json()["result"] == {"done": [app_id], "skipped": []}
    assert len(sent_invites) == 2 and (await db.get_application(app_id))["stage"] == "interview_invited"


async def test_chase_followups_skips_a_candidate_emailed_in_the_last_2_days(client, as_user, hr_user, app_id, scripted_chat):
    await _stale_invite(app_id, hr_user.id)
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into reminders (application_id, stage, sent_at) values (%s, 'interview_invited', now() - interval '1 day')",
            (app_id,),
        )
    model = scripted_chat(AIMessage(content="", tool_calls=[_call("chase_followups", {"job_id": None})]), AIMessage(content="Ok."))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Kejar"})
    assert "card" not in [e["event"] for e in events]
    [answer] = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert answer == {"error": "Everyone who hasn't booked was emailed in the last 2 days: no chase needed yet"}
    assert await _count("pending_actions") == 0


async def test_bulk_reject_refuses_empty_and_over_100(client, as_user, hr_user, app_id, scripted_chat):
    calls = [
        _call("bulk_reject", {"application_ids": []}, "call_1"),
        _call("bulk_reject", {"application_ids": [str(uuid.uuid4()) for _ in range(101)]}, "call_2"),
        _call("bulk_reject", {"application_ids": [app_id, "not-an-id"]}, "call_3"),
        _call("chase_followups", {"job_id": None}, "call_4"),  # nobody waits on a booking
    ]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="Tidak bisa."))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Tolak"})
    assert "card" not in [e["event"] for e in events] and events[-1]["event"] == "done"
    answers = {m.tool_call_id: json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)}
    assert answers == {
        "call_1": {"error": "Give 1 to 100 application ids"},
        "call_2": {"error": "Give 1 to 100 application ids"},
        "call_3": {"error": "No application with id not-an-id"},
        "call_4": {"error": "Nobody has waited 2 days or more to book an interview"},
    }
    assert await _count("pending_actions") == 0


async def test_bulk_reject_refuses_candidates_outside_belum_memenuhi(client, as_user, hr_user, two_app_ids, scripted_chat):
    failing, strong = two_app_ids
    for a in two_app_ids:
        await runner.run_screening(a)
    await _failing(failing)  # `strong` keeps lane rekomendasi_kuat
    model = scripted_chat(AIMessage(content="", tool_calls=[_reject(failing, strong)]), AIMessage(content="Tidak bisa."))
    as_user(hr_user)
    await sse(client, f"/chat/sessions/{await _session(client)}/messages", {"text": "Tolak"})
    [answer] = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert answer == {"error": f"{tools.REJECT_ONLY}. Not eligible: {strong}"}
    assert await _count("pending_actions") == 0


async def _group_cards(client, scripted_chat, job_id: str) -> list[dict]:
    scripted_chat(AIMessage(content="", tool_calls=[_call("prepare_rejection_groups", {"job_id": job_id})]), AIMessage(content="ok"))
    events = await sse(client, f"/chat/sessions/{await _session(client)}/messages", {"text": "Tolak yang gagal"})
    return [{k: v for k, v in e.items() if k != "event"} for e in events if e["event"] == "card"]


async def test_rejection_groups_make_one_card_per_failed_must_with_code_text(client, as_user, hr_user, screen_sequence, scripted_chat):
    job_id = await _open_job()
    async with db.pool.connection() as conn:  # a second must-have for the second group
        await conn.execute(
            "update jobs set checklist = jsonb_set(checklist, '{items}', checklist->'items' || "
            "'[{\"id\": \"m2\", \"kind\": \"must\", \"text\": \"Domisili Bekasi\"}]') where id = %s", (job_id,)
        )
    screen_sequence(*[_screen(f"{n}@example.com") for n in range(8)])
    ids = [await db.create_application(job_id, f"{job_id}/{n}.pdf", f"{n}.pdf", "application/pdf") for n in range(8)]
    for a in ids:
        await runner.run_screening(a)
    for a in ids[:6]:
        await _failing(a, "m2")
    await _failing(ids[6], "m1")  # ids[7] stays rekomendasi_kuat: never in a card
    as_user(hr_user)
    cards = sorted(await _group_cards(client, scripted_chat, job_id), key=lambda c: len(c["items"]))
    assert [c["summary"] for c in cards] == [
        "Tolak 1 kandidat untuk Finance Manager? Tidak terpenuhi: Menguasai Excel",
        "Tolak 6 kandidat untuk Finance Manager? Tidak terpenuhi: Domisili Bekasi",
    ]
    assert {i["id"] for i in cards[1]["items"]} == set(ids[:6])
    assert len(cards[1]["examples"]) == 5 and {e["id"] for e in cards[1]["examples"]} <= set(ids[:6])
    assert all(e["reason"] == "Domisili Bekasi" for e in cards[1]["examples"])


async def test_rejection_groups_with_nobody_failing_makes_no_card(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)  # lane rekomendasi_kuat
    job_id = str((await db.get_application(app_id))["job_id"])
    as_user(hr_user)
    assert await _group_cards(client, scripted_chat, job_id) == []
    assert await _count("pending_actions") == 0


async def test_hr_takes_a_candidate_out_before_confirming(client, as_user, hr_user, two_app_ids, scripted_chat):
    out, kept = two_app_ids
    for a in two_app_ids:
        await runner.run_screening(a)
        await _failing(a)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(out, kept))
    r = await client.post(f"/chat/actions/{card['id']}/confirm", json={"excluded_item_ids": [out]})
    assert r.json()["result"] == {
        "done": [kept], "skipped": [{"id": out, "label": "Ani · Finance Manager", "reason": "Dikeluarkan oleh HR"}],
    }
    assert (await db.get_application(out))["stage"] == "needs_review"
    assert (await db.get_application(kept))["stage"] == "rejected_pending"


async def test_a_duplicate_item_id_in_the_screen_does_not_break_groups(app_id):
    await runner.run_screening(app_id)
    await _failing(app_id)
    async with db.pool.connection() as conn:  # the LLM repeated m1
        await conn.execute(
            "update applications set screen = jsonb_set(screen, '{results}', (screen->'results') || (screen->'results')) where id = %s",
            (app_id,),
        )
    job_id = str((await db.get_application(app_id))["job_id"])
    [row] = await queries.failing_must(job_id=job_id)
    assert row["reason"] == "Menguasai Excel" and row["evidence"] == "Menguasai Excel"
    assert await queries.failing_must(job_id="not-a-uuid") == []


async def test_cards_left_running_by_a_restart_are_failed(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await _failing(app_id)
    as_user(hr_user)
    _, _, running = await _card(client, scripted_chat, _reject(app_id))
    _, _, pending = await _card(client, scripted_chat, _reject(app_id))
    async with db.pool.connection() as conn:  # as if the server stopped mid-confirm
        await conn.execute("update pending_actions set status = 'running' where id = %s", (running["id"],))
    await actions.fail_running_cards()
    assert await actions.get_card(running["id"], hr_user.id) == {
        **running, "status": "failed", "result": {"error": "Terhenti karena server dimulai ulang. Cek papan lowongan sebelum mencoba lagi."},
    }
    assert await actions.get_card(pending["id"], hr_user.id) == pending
    rows = await _rows_of("select id::text as id, decided_at from pending_actions")
    assert {r["id"]: r["decided_at"] is not None for r in rows} == {running["id"]: True, pending["id"]: False}


async def test_old_tool_outputs_reach_the_model_cleared_but_stay_saved(client, as_user, hr_user, app_id, scripted_chat, monkeypatch):
    await runner.run_screening(app_id)
    await _failing(app_id)
    monkeypatch.setattr(chat_agent, "CLEAR_TOOL_OUTPUTS_OVER", 0)  # every model call is over the limit
    reads = [AIMessage(content="", tool_calls=[_call("pipeline_status", {}, f"call_{n}")]) for n in range(2, 6)]
    model = scripted_chat(AIMessage(content="", tool_calls=[_reject(app_id)]), *reads, AIMessage(content="Press Confirm."))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Tolak dia"})
    [card] = [{k: v for k, v in e.items() if k != "event"} for e in events if e["event"] == "card"]
    sent = [m.content for m in model.calls[-1] if isinstance(m, ToolMessage)]
    assert len(sent) == 5 and sent[0] == "[cleared]" and "[cleared]" not in sent[1:]  # the 4 newest stay
    saved = (await chat_agent.agent_for("hr").aget_state({"configurable": {"thread_id": f"chat-{sid}"}})).values["messages"]
    assert json.loads(next(m for m in saved if isinstance(m, ToolMessage)).content)["pending_action_id"] == card["id"]
    assert [{k: v for k, v in e.items() if k != "at"} for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]] == [
        {"type": "user", "text": "Tolak dia"},
        {"type": "card", "card": card},
        {"type": "assistant", "text": "Press Confirm."},
    ]


def _draft(**kw) -> dict:
    args = {"title": "Staff Akuntansi", "kualifikasi": "Menguasai Excel\n\nMin. 2 tahun pengalaman\n", "persona": "Menyusun laporan keuangan"}
    return _call("draft_job_description", {**args, **kw})


def _stub_checklist(monkeypatch):
    async def fake(kualifikasi, persona):
        return checklist_mod.Checklist(items=[checklist_mod.ChecklistItem(id="m1", kind="must", text="Menguasai Excel")], excluded=[])
    monkeypatch.setattr(checklist_mod, "generate_checklist", fake)


async def test_draft_job_card_then_confirm_creates_a_draft(client, as_user, hr_user, scripted_chat, monkeypatch):
    _stub_checklist(monkeypatch)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _draft())
    assert card["kind"] == "draft_job" and card["summary"] == 'Buat draf lowongan "Staff Akuntansi"?'
    assert card["items"] == [
        {"id": "k1", "label": "Menguasai Excel"},
        {"id": "k2", "label": "Min. 2 tahun pengalaman"},
        {"id": "p1", "label": "Menyusun laporan keuangan"},
    ]
    assert await _count("jobs") == 0
    body = (await _confirm(client, card["id"])).json()
    [job] = await _rows_of("select id::text as id, status, title from jobs")
    assert job["status"] == "draft" and job["title"] == "Staff Akuntansi"
    assert body["status"] == "done" and body["result"] == {"done": [job["id"]], "skipped": [], "link": f"/jobs/new?id={job['id']}"}


async def test_draft_job_ai_failure_marks_the_card_failed(client, as_user, hr_user, scripted_chat, monkeypatch):
    async def boom(kualifikasi, persona):
        raise checklist_mod.ChecklistError("llm down")
    monkeypatch.setattr(checklist_mod, "generate_checklist", boom)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _draft())
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "failed" and body["result"] == {"error": "Checklist gagal dibuat. Coba lagi."}
    assert await _count("jobs") == 0


async def test_draft_job_refuses_an_empty_title_or_text(client, as_user, hr_user, scripted_chat):
    calls = [_draft(title=" ", ), _draft(kualifikasi="\n "), _draft(persona="")]
    calls = [{**c, "id": f"call_{i}"} for i, c in enumerate(calls)]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="Tidak bisa."))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Buat lowongan"})
    assert "card" not in [e["event"] for e in events]
    answers = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert answers == [{"error": "Give a title, the kualifikasi and the persona"}] * 3


async def _candidate_of(app_id: str) -> str:
    await runner.run_screening(app_id)  # saves the candidate (Ani, 5 years, Excel)
    return str((await db.get_application(app_id))["candidate_id"])


def _add(job_id: str, *candidate_ids: str) -> dict:
    return _call("add_to_job", {"job_id": job_id, "candidate_ids": list(candidate_ids)})


@pytest.fixture
def uploads(monkeypatch):
    """CV storage stubbed: a download returns bytes that name the path, an upload is recorded."""
    sent = []

    async def download(path):
        return f"bytes of {path}".encode()

    async def upload(path, data, mime):
        sent.append((path, data, mime))
    monkeypatch.setattr(storage, "download_cv", download)
    monkeypatch.setattr(storage, "upload_cv", upload)
    return sent


async def test_talent_pool_matches_profile_and_excludes_current_job(app_id):
    job_a = str((await db.get_application(app_id))["job_id"])
    job_b = await _open_job()
    cid = await _candidate_of(app_id)
    [row] = await queries.talent_pool(job_b, "excel", None)
    assert row == {
        "candidate_id": cid, "name": "Ani", "skills": ["Excel"], "years_experience": 5.0, "roles": ["Accountant"],
        "job_title": "Finance Manager", "last_stage": (await db.get_application(app_id))["stage"],
    }
    assert [r["candidate_id"] for r in await queries.talent_pool(job_b, "ani", 5)] == [cid]
    assert await queries.talent_pool(job_a, "excel", None) == []  # already applied to this job
    assert await queries.talent_pool(job_b, "python", None) == []
    assert await queries.talent_pool(job_b, None, 6) == []
    assert await queries.talent_pool("nope", None, None) == []
    tool_rows = json.loads(await tools.talent_pool_search.ainvoke({"job_id": job_b, "text": "excel"}))
    assert [r["candidate_id"] for r in tool_rows] == [cid]


async def test_add_to_job_copies_the_cv_and_screens(client, as_user, hr_user, app_id, scripted_chat, uploads, monkeypatch):
    cid = await _candidate_of(app_id)
    job_b, job_c = await _open_job(), await _open_job()
    newer = await db.create_application(job_b, "x/newer.pdf", "newer.pdf", "application/pdf")
    await db.set_candidate(newer, cid)  # the candidate's latest application is the CV source
    started = []
    monkeypatch.setattr(runner, "start_screening", started.append)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _add(job_c, cid))
    assert card["kind"] == "add_to_job" and card["summary"] == "Tambahkan 1 kandidat lama ke Finance Manager?"
    assert card["items"] == [{"id": cid, "label": "Ani · Finance Manager"}]
    assert await _count("applications") == 2
    body = (await _confirm(client, card["id"])).json()
    [created] = await _rows_of(
        f"select id::text as id, stage, candidate_id::text as candidate_id, cv_path, cv_filename, cv_mime "
        f"from applications where job_id = '{job_c}'"
    )
    assert body["status"] == "done" and body["result"] == {"done": [cid], "skipped": [], "apps": {cid: created["id"]}}
    assert created["stage"] == "screening" and created["candidate_id"] == cid
    assert created["cv_filename"] == "newer.pdf" and created["cv_mime"] == "application/pdf"
    assert uploads == [(created["cv_path"], b"bytes of x/newer.pdf", "application/pdf")]
    assert created["cv_path"].startswith(f"{job_c}/")
    assert started == [created["id"]]
    assert await stage_path(created["id"]) == [None, "screening"]
    await runner.run_screening(created["id"])  # the screen lands on the same candidate
    assert str((await db.get_application(created["id"]))["candidate_id"]) == cid and await _count("candidates") == 1


async def test_add_to_job_skips_existing_and_closed(client, as_user, hr_user, app_id, scripted_chat, uploads, monkeypatch):
    job_a = str((await db.get_application(app_id))["job_id"])
    job_b = await _open_job()
    cid = await _candidate_of(app_id)
    monkeypatch.setattr(runner, "start_screening", lambda _: None)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _add(job_a, cid))
    body = (await _confirm(client, card["id"])).json()
    assert body["result"] == {
        "done": [], "skipped": [{"id": cid, "label": "Ani · Finance Manager", "reason": "Sudah melamar di lowongan ini"}],
        "apps": {},
    }
    _, _, card = await _card(client, scripted_chat, _add(job_b, cid))
    async with db.pool.connection() as conn:  # closed after the preview, before Confirm
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_b,))
    body = (await _confirm(client, card["id"])).json()
    assert body["result"]["done"] == [] and body["result"]["skipped"][0]["reason"] == "Lowongan tidak sedang dibuka"
    assert uploads == [] and await _count("applications") == 1


async def test_add_to_job_refuses_bad_ids(client, as_user, hr_user, app_id, scripted_chat):
    job_b, closed = await _open_job(), await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (closed,))
    cid = await _candidate_of(app_id)
    calls = [_add(job_b), _add(job_b, str(uuid.uuid4())), _add("nope", cid), _add(closed, cid), _add(job_b, *[cid] * 2)]
    calls = [{**c, "id": f"call_{i}"} for i, c in enumerate(calls)]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="ok"))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Tambah"})
    answers = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [bool(a.get("error")) for a in answers] == [True, True, True, True, False]  # duplicates collapse to one
    assert answers[3] == {"error": "Lowongan tidak sedang dibuka"}
    assert [e["event"] for e in events].count("card") == 1


# CVs attached in the chat

PDF, PNG = b"%PDF-1.4 test", b"\x89PNG\r\n\x1a\n test"


@pytest.fixture
def staged(monkeypatch):
    """CV storage stubbed with a dict: path -> (bytes, mime)."""
    store = {}

    async def upload(path, data, mime):
        store[path] = (data, mime)

    async def download(path):
        return store[path][0]
    monkeypatch.setattr(storage, "download_cv", download)
    monkeypatch.setattr(storage, "upload_cv", upload)
    return store


def _upload(sid: str, *files: tuple[str, bytes]):
    return {"url": f"/chat/sessions/{sid}/files", "files": [("files", (n, d, "application/octet-stream")) for n, d in files]}


def _screen_cvs(job_id: str, *files: dict) -> dict:
    return _call("upload_cvs", {"job_id": job_id, "files": list(files)})


async def test_staged_files_then_confirm_screens_them(client, as_user, hr_user, pipeline, scripted_chat, staged, monkeypatch):
    job_id = await _open_job()
    started = []
    monkeypatch.setattr(runner, "start_screening", started.append)
    as_user(hr_user)
    sid = await _session(client)
    r = await client.post(**_upload(sid, ("ani.pdf", PDF), ("budi.png", PNG)))
    assert r.status_code == 200 and r.json()["rejected"] == []
    ani, budi = r.json()["files"]
    assert [f["filename"] for f in (ani, budi)] == ["ani.pdf", "budi.png"]
    assert ani["file_id"].startswith(f"chat/{sid}/") and set(staged) == {ani["file_id"], budi["file_id"]}
    scripted_chat(AIMessage(content="", tool_calls=[_screen_cvs(job_id, ani, budi)]), AIMessage(content="Press Confirm."))
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Attached: ani.pdf (...)"})
    [card] = [e for e in events if e["event"] == "card"]
    assert card["kind"] == "upload_cvs" and card["summary"] == "Nilai 2 CV untuk Finance Manager?"
    assert card["items"] == [{"id": ani["file_id"], "label": "ani.pdf"}, {"id": budi["file_id"], "label": "budi.png"}]
    assert await _count("applications") == 0
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done" and body["result"] == {"done": [ani["file_id"], budi["file_id"]], "skipped": []}
    rows = await _rows_of(f"select id::text as id, stage, cv_path, cv_filename, cv_mime from applications where job_id = '{job_id}' order by cv_filename")
    assert [(r["stage"], r["cv_filename"], r["cv_mime"]) for r in rows] == [
        ("screening", "ani.pdf", "application/pdf"), ("screening", "budi.png", "image/png"),
    ]
    # each CV is copied into the job's folder, so no application shares a staged file another card can also use
    assert all(r["cv_path"].startswith(f"{job_id}/") for r in rows)
    assert [staged[r["cv_path"]] for r in rows] == [(PDF, "application/pdf"), (PNG, "image/png")]
    assert sorted(started) == sorted(r["id"] for r in rows)


async def test_staging_rejects_bad_files_like_the_board(client, as_user, hr_user, pipeline, staged):
    as_user(hr_user)
    sid = await _session(client)
    r = await client.post(**_upload(sid, ("cv.pdf", b"PK\x03\x04 docx"), ("ok.pdf", PDF)))
    assert r.status_code == 200
    assert r.json()["rejected"] == [{"filename": "cv.pdf", "reason": "Bukan PDF atau gambar"}]
    [ok] = r.json()["files"]
    assert ok["filename"] == "ok.pdf" and list(staged) == [ok["file_id"]]
    assert (await client.post(f"/chat/sessions/{sid}/files")).status_code == 422
    assert (await client.post(**_upload(sid, *[(f"{i}.pdf", PDF) for i in range(201)]))).status_code == 413


async def test_staging_is_hr_only_and_own_session_only(client, as_user, hr_user, ceo_user, other_hr, staged):
    as_user(hr_user)
    sid = await _session(client)
    as_user(ceo_user)
    r = await client.post(**_upload(sid, ("a.pdf", PDF)))
    assert r.status_code == 403 and r.json() == {"detail": "Khusus HR"}
    as_user(other_hr)
    assert (await client.post(**_upload(sid, ("a.pdf", PDF)))).status_code == 404
    assert staged == {}


async def test_upload_cvs_refuses_files_from_another_session(client, as_user, hr_user, pipeline, scripted_chat, staged):
    job_id, closed = await _open_job(), await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (closed,))
    as_user(hr_user)
    other = await _session(client)
    sid = await _session(client)
    [theirs] = (await client.post(**_upload(other, ("a.pdf", PDF)))).json()["files"]
    [mine] = (await client.post(**_upload(sid, ("b.pdf", PDF)))).json()["files"]
    calls = [
        _screen_cvs(job_id, theirs), _screen_cvs(job_id, mine, theirs), _screen_cvs(job_id, {"file_id": f"chat/{sid}/../x", "filename": "x.pdf"}),
        _screen_cvs(job_id), _screen_cvs("nope", mine), _screen_cvs(closed, mine), _screen_cvs(job_id, mine, mine),
    ]
    calls = [{**c, "id": f"call_{i}"} for i, c in enumerate(calls)]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="ok"))
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Screen"})
    answers = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert [bool(a.get("error")) for a in answers] == [True] * 6 + [False]  # duplicates collapse to one
    assert answers[5] == {"error": "Lowongan tidak sedang dibuka"}
    assert [e["event"] for e in events].count("card") == 1
    assert (await _rows_of("select kind from pending_actions")) == [{"kind": "upload_cvs"}]


async def test_upload_cvs_skips_everything_when_the_job_is_closed(client, as_user, hr_user, pipeline, scripted_chat, staged, monkeypatch):
    job_id = await _open_job()
    monkeypatch.setattr(runner, "start_screening", lambda _: None)
    as_user(hr_user)
    sid = await _session(client)
    [f] = (await client.post(**_upload(sid, ("a.pdf", PDF)))).json()["files"]
    scripted_chat(AIMessage(content="", tool_calls=[_screen_cvs(job_id, f)]), AIMessage(content="ok"))
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Screen"})
    [card] = [e for e in events if e["event"] == "card"]
    assert card["summary"] == "Nilai 1 CV untuk Finance Manager?"
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done" and body["result"]["done"] == []
    assert body["result"]["skipped"] == [{"id": f["file_id"], "label": "a.pdf", "reason": "Lowongan tidak sedang dibuka"}]
    assert await _count("applications") == 0


# One item raising an unexpected error is skipped; the rest of the card still runs and the card ends done.

@pytest.mark.parametrize("tool", ["bulk_reject", "chase_followups"])
async def test_each_item_error_is_skipped_not_fatal(client, as_user, hr_user, two_app_ids, scripted_chat, sent_invites, monkeypatch, tool):
    first, second = two_app_ids
    for a in two_app_ids:
        if tool == "chase_followups":
            await _stale_invite(a, hr_user.id)
        else:
            await runner.run_screening(a)
            await _failing(a)
    real = main.apply_action

    async def flaky(application_id, action, user):
        if application_id == first:
            raise RuntimeError("boom")
        await real(application_id, action, user)
    monkeypatch.setattr(main, "apply_action", flaky)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _reject(first, second) if tool == "bulk_reject" else _call("chase_followups", {}))
    [card_first] = [i for i in card["items"] if i["id"] == first]
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done"
    assert body["result"] == {"done": [second], "skipped": [{**card_first, "reason": "Terjadi kesalahan"}]}


async def test_add_to_job_item_error_is_skipped_not_fatal(client, as_user, hr_user, screen_sequence, scripted_chat, uploads, monkeypatch):
    screen_sequence(_screen("a@example.com"), _screen("b@example.com"))
    job_b, job_c = await _open_job(), await _open_job()
    cids = []
    for n in (1, 2):
        a = await db.create_application(job_b, f"x/{n}.pdf", f"{n}.pdf", "application/pdf")
        await runner.run_screening(a)
        await _failing(a)
        cids.append(str((await db.get_application(a))["candidate_id"]))
    first, second = cids
    monkeypatch.setattr(runner, "start_screening", lambda _: None)
    real = storage.download_cv

    async def flaky(path):
        if path == "x/1.pdf":
            raise RuntimeError("storage down")
        return await real(path)
    monkeypatch.setattr(storage, "download_cv", flaky)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _add(job_c, first, second))
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done"
    assert body["result"]["done"] == [second]
    assert [(s["id"], s["reason"]) for s in body["result"]["skipped"]] == [(first, "Terjadi kesalahan")]
    assert await _count("applications") == 3


async def test_upload_cvs_item_error_is_skipped_not_fatal(client, as_user, hr_user, pipeline, scripted_chat, staged, monkeypatch):
    job_id = await _open_job()
    monkeypatch.setattr(runner, "start_screening", lambda _: None)
    as_user(hr_user)
    sid = await _session(client)
    first, second = (await client.post(**_upload(sid, ("a.pdf", PDF), ("b.pdf", PDF)))).json()["files"]
    real = storage.download_cv

    async def flaky(path):
        if path == first["file_id"]:
            raise RuntimeError("storage down")
        return await real(path)
    monkeypatch.setattr(storage, "download_cv", flaky)
    scripted_chat(AIMessage(content="", tool_calls=[_screen_cvs(job_id, first, second)]), AIMessage(content="ok"))
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "Screen"})
    [card] = [e for e in events if e["event"] == "card"]
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done" and body["result"]["done"] == [second["file_id"]]
    assert body["result"]["skipped"] == [{"id": first["file_id"], "label": "a.pdf", "reason": "Terjadi kesalahan"}]
    assert await _count("applications") == 1


async def test_chase_confirmations_resends_the_form_to_silent_candidates(client, as_user, hr_user, app_id, scripted_chat, sent_confirmations):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    async with db.pool.connection() as conn:
        await conn.execute("update confirmations set sent_at = now() - interval '3 days'")
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _call("chase_confirmations", {}))
    assert card["kind"] == "resend_confirmation" and card["items"] == [{"id": app_id, "label": "Ani · Finance Manager"}]
    r = await _confirm(client, card["id"])
    assert r.json()["result"] == {"done": [app_id], "skipped": []}
    assert len(sent_confirmations) == 2 and sent_confirmations[0][1] != sent_confirmations[1][1]  # a new link
