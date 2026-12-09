"""HR takes a candidate's conversation over (6 Dec 2026): the agent hands it over and stays silent, HR replies by
WhatsApp or email, the agent answers once when HR is silent 12 hours after the candidate's last message, and the
conversation goes back to the agent after 3 quiet days, on "Kembalikan ke Agent", or at a step the agent handles."""
import asyncio
from datetime import timedelta

import pytest

from app import chat_apply, db, email, main
from app.chat_apply import ApplyTurn
from tests.conftest import _open_job
from tests.test_whatsapp import NUMBER, _inbound, wa  # noqa: F401 (fixture)


async def _candidate(phone=NUMBER, email_address=None) -> tuple[str, str]:
    job = await _open_job()
    app = await db.create_application(job, f"{job}/x.pdf", "x.pdf", "application/pdf", "karir", f"{job}:x", {"phone": phone}, consent=True)
    async with db.pool.connection() as conn:
        cid = (await (await conn.execute("insert into candidates (name, phone_e164, email) values ('Alya', %s, %s) returning id::text as id",
                                         (phone, email_address))).fetchone())["id"]
    await db.set_candidate(app, cid)
    return app, cid


async def _state(cid: str) -> dict:
    async with db.pool.connection() as conn:
        return await (await conn.execute("select * from candidates where id = %s", (cid,))).fetchone()


@pytest.fixture
def turns(monkeypatch):
    seen = []

    def _set(*replies):
        it = iter(replies)

        async def fake(jobs, pending, history, channel, applications=None, hr_handling=False):
            seen.append(hr_handling)
            return next(it), (50, 10)
        monkeypatch.setattr(chat_apply, "_apply_turn", fake)
    _set.seen = seen
    return _set


async def test_the_agent_hands_over_then_stays_silent_and_files_the_message(client, wa, turns):  # noqa: F811
    app, cid = await _candidate()
    turns(ApplyTurn(reply="Pertanyaan ini akan dijawab langsung oleh tim HR, Kak.", action="none", needs_hr=True, asked_for_hr=True))
    await _inbound(client, "Gajinya bisa nego?", "h1")
    assert wa[-1][1].startswith("Pertanyaan ini akan dijawab") and (await _state(cid))["conversation"] == "waiting_hr"
    before = len(wa)
    turns()  # no AI turn may happen now
    await _inbound(client, "Halo?", "h2")
    assert len(wa) == before  # silent while HR holds it
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select application_id::text as a from whatsapp_messages where external_id = 'h2'")).fetchone()
    assert row["a"] == app  # filed under the candidate, not "Pesan belum dikenali"


async def test_hr_replies_by_the_chosen_channel_and_hands_back(client, as_user, hr_user, wa, monkeypatch):  # noqa: F811
    app, cid = await _candidate(email_address="alya@example.com")
    mails = []

    async def fake(to, subject, body, *a, **k):
        mails.append((to, body))
    monkeypatch.setattr(email, "send_email", fake)
    as_user(hr_user)
    r = await client.post(f"/applications/{app}/reply", json={"channel": "email", "text": "Halo Kak Alya, gaji bisa dibicarakan."})
    assert r.json() == {"sent": True, "conversation": "hr"} and mails == [(["alya@example.com"], "Halo Kak Alya, gaji bisa dibicarakan.")]
    assert wa == [] and (await _state(cid))["conversation"] == "hr"
    await client.post(f"/applications/{app}/reply", json={"channel": "whatsapp", "text": "Atau lewat WA ya, Kak."})
    assert wa[-1] == (NUMBER, "Atau lewat WA ya, Kak.")
    assert (await client.post(f"/applications/{app}/hand-back")).json() == {"conversation": "agent"}
    assert (await _state(cid))["conversation"] == "agent"


async def test_the_ceo_cannot_reply_to_a_candidate(client, as_user, ceo_user):
    app, _ = await _candidate()
    as_user(ceo_user)
    assert (await client.post(f"/applications/{app}/reply", json={"channel": "whatsapp", "text": "x"})).status_code == 403


async def _age(cid: str, **ago: timedelta) -> None:
    sets = ", ".join(f"{k} = now() - %s" for k in ago)
    async with db.pool.connection() as conn:
        await conn.execute(f"update candidates set {sets} where id = %s", (*ago.values(), cid))


async def test_after_12_silent_hours_the_agent_answers_once(client, wa, turns, monkeypatch):  # noqa: F811
    app, cid = await _candidate()
    await db.hand_to_hr(cid)
    await _inbound(client, "Kak, kapan ada kabar?", "h3")  # silent: HR holds it
    sent = len(wa)
    await main.hr_conversations(in_hours=True)
    assert len(wa) == sent  # not 12 hours yet
    await _age(cid, last_in_at=timedelta(hours=13))
    await main.hr_conversations(in_hours=False)
    assert len(wa) == sent  # at night the answer waits until 08.00 WIB
    turns(ApplyTurn(reply="Lamaran Kakak sedang ditinjau; tim HR akan membalas.", action="none"))
    await main.hr_conversations(in_hours=True)
    assert wa[-1][1] == "Lamaran Kakak sedang ditinjau; tim HR akan membalas." and turns.seen == [True]
    assert (await _state(cid))["conversation"] == "waiting_hr"  # still HR's
    await main.hr_conversations(in_hours=True)
    assert len(wa) == sent + 1  # once per candidate message: no second answer


async def test_an_hr_reply_after_the_candidate_message_means_no_agent_answer(client, wa, turns):  # noqa: F811
    _, cid = await _candidate()
    await db.hand_to_hr(cid)
    await _inbound(client, "Kak?", "h4")
    await _age(cid, last_in_at=timedelta(hours=13))
    await db.hr_replied(cid)
    turns()
    sent = len(wa)
    await main.hr_conversations(in_hours=True)
    assert len(wa) == sent


async def test_back_to_the_agent_after_3_quiet_days_or_at_a_step_it_handles(client, wa, monkeypatch):  # noqa: F811
    app, cid = await _candidate()
    await db.hr_replied(cid)
    await _age(cid, hr_replied_at=timedelta(days=4), hr_since=timedelta(days=4))
    await main.hr_conversations(in_hours=True)
    assert (await _state(cid))["conversation"] == "agent"
    await db.hr_replied(cid)
    await db.set_stage(app, "confirming")
    assert (await _state(cid))["conversation"] == "agent"


async def test_hr_is_emailed_once_per_handed_over_conversation(client, monkeypatch):
    _, cid = await _candidate()
    staff = []

    async def fake(subject, body):
        staff.append(subject)
    monkeypatch.setattr(email, "send_staff_email", fake)
    await db.hand_to_hr(cid)
    await main.hr_conversations(in_hours=True)
    await main.hr_conversations(in_hours=True)
    assert staff == ["Perlu dibalas HR: 1 percakapan kandidat"]


async def test_agent_hrs_to_do_lists_conversations_waiting_for_hr(client, as_user, hr_user, scripted_chat):
    from tests.test_chat_actions import _call
    from tests.test_chat_more_tools import _answers
    app, cid = await _candidate()
    await db.hand_to_hr(cid)
    as_user(hr_user)
    [todo] = await _answers(client, scripted_chat, _call("my_todo", {}))
    assert [(c["name"], c["application_id"], c["conversation"]) for c in todo["candidates_waiting_for_hr_reply"]] == [("Alya", app, "waiting_hr")]
    await db.hr_replied(cid)  # HR answered and the candidate has not written since: nothing waits
    [todo] = await _answers(client, scripted_chat, _call("my_todo", {}))
    assert todo["candidates_waiting_for_hr_reply"] == []


async def test_hr_messages_are_marked_for_the_agent_and_on_the_page(client, as_user, hr_user, wa):  # noqa: F811
    app, _ = await _candidate()
    as_user(hr_user)
    await client.post(f"/applications/{app}/reply", json={"channel": "whatsapp", "text": "Tidak ada bro"})
    history = await db.recent_whatsapp(NUMBER)
    assert history[-1] == {"direction": "out", "body": "[Tim HR] Tidak ada bro"}  # the agent never takes it for its own
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select body, sent_by from whatsapp_messages where direction = 'out'")).fetchone()
    assert row == {"body": "Tidak ada bro", "sent_by": "hr"}  # stored as written; the page labels it HR


async def test_hand_back_answers_the_message_that_was_waiting(client, as_user, hr_user, wa, turns):  # noqa: F811
    app, cid = await _candidate()
    await db.hand_to_hr(cid)
    await _inbound(client, "CS Semarang", "h9")  # silent: HR holds it
    sent = len(wa)
    turns(ApplyTurn(reply="Baik, Kak, untuk posisi Customer Service ya.", action="none"))
    as_user(hr_user)
    await client.post(f"/applications/{app}/hand-back")
    await asyncio.gather(*main._background)
    assert len(wa) == sent + 1 and wa[-1][1] == "Baik, Kak, untuk posisi Customer Service ya."
