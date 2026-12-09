"""8 Dec 2026: the agent asks "Mau saya teruskan ke tim HR, Kak?" before handing a conversation over, unless the
candidate asked for HR; HR sees why; answers given while HR holds it are still saved; a burst gets one reply; the slot
list is shown once; the agent keeps its own name."""
from app import candidate_chat, chat_apply, db
from app.candidate_chat import Salary
from app.chat_apply import ApplyTurn
from tests.test_hr_takeover import _candidate, _state, turns  # noqa: F401 (fixture)
from tests.test_whatsapp import (  # noqa: F401 (fixtures)
    NUMBER,
    _asked,
    _conversation,
    _inbound,
    _turn,
    agent,
    wa,
)


async def _candidate_id(app_id: str) -> str:
    return (await db.get_application(app_id))["candidate_id"]


async def test_a_question_only_hr_can_answer_is_offered_first(client, app_id, hr_user, wa, screen_sequence, agent):  # noqa: F811
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(offer_hr=True, escalate_reason="Apakah ada mess karyawan?", reply="Info mess belum ada di data saya."))
    await _inbound(client, "ada mess karyawan kak?", "m1")
    assert wa[-1][1].endswith(candidate_chat.OFFER_HR) and await _conversation(app_id) == "agent"  # asked, not handed over
    await _inbound(client, "boleh kak", "m2")  # the yes: code, no AI turn
    state = await _state(str(await _candidate_id(app_id)))
    assert (state["conversation"], state["hr_reason"], state["hr_offer_at"]) == ("waiting_hr", "Apakah ada mess karyawan?", None)
    assert wa[-1][1] == candidate_chat.HR_TAKEN


async def test_anything_but_yes_drops_the_offer_and_the_agent_carries_on(client, app_id, hr_user, wa, screen_sequence, agent):  # noqa: F811
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(offer_hr=True, escalate_reason="Mess?", reply="Mau saya teruskan ke tim HR, Kak?"),
          _turn(domicile="Bekasi", reply="Baik, Kak. Kapan bisa mulai bekerja?"))
    await _inbound(client, "ada mess?", "m1")
    await _inbound(client, "ga usah kak, saya di bekasi", "m2")
    state = await _state(str(await _candidate_id(app_id)))
    assert state["conversation"] == "agent" and state["hr_offer_at"] is None
    assert wa[-1][1] == "Baik, Kak. Kapan bisa mulai bekerja?"


async def test_asking_for_hr_still_hands_over_at_once_with_the_reason(client, app_id, hr_user, wa, screen_sequence, agent):  # noqa: F811
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(escalate=True, reply="Pertanyaan Anda kami teruskan ke tim HR."))
    await _inbound(client, "saya mau bicara dengan HR", "m1")
    assert (await _state(str(await _candidate_id(app_id))))["hr_reason"] == "Kandidat minta bicara dengan HR"


async def test_while_hr_holds_it_answers_are_still_saved(client, app_id, hr_user, wa, screen_sequence, agent):  # noqa: F811
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(escalate=True, reply="Kami teruskan ke tim HR."),
          _turn(start_date_text="Segera", expected_salary=Salary(raw="5 jt", min=5_000_000, max=None, kind="exact")))
    await _inbound(client, "mau bicara dengan HR", "m1")
    sent = len(wa)
    await _inbound(client, "sekarang bisa kak, gaji 5 jt", "m2")
    assert len(wa) == sent  # still silent
    c = await db.confirmation_row(app_id)
    assert (c["start_date_text"], c["salary_min"]) == ("Segera", 5_000_000)


async def test_a_burst_gets_one_reply(client, app_id, hr_user, wa, screen_sequence, agent, monkeypatch):  # noqa: F811
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(reply="satu"), _turn(reply="dua"))
    newer = iter([True, False])  # the first message's answer finds the second one already in

    async def fake(phone, message_id):
        return next(newer)
    monkeypatch.setattr(db, "newer_whatsapp_in", fake)
    sent = len(wa)
    await _inbound(client, "benar kak", "m1")
    await _inbound(client, "cakep", "m2")
    assert [t for _, t in wa[sent:]] == ["dua"]


async def test_the_other_agent_also_asks_first(client, wa, turns):  # noqa: F811
    _, cid = await _candidate()
    turns(ApplyTurn(reply="Soal gaji akan dijawab tim HR.", action="none", needs_hr=True, hr_reason="Gaji bisa nego?"))
    await _inbound(client, "gajinya bisa nego?", "h1")
    state = await _state(cid)
    assert state["conversation"] == "agent" and state["hr_offer_reason"] == "Gaji bisa nego?"
    assert wa[-1][1].endswith("Mau saya teruskan ke tim HR, Kak?")
    await _inbound(client, "iya", "h2")
    assert (await _state(cid))["conversation"] == "waiting_hr"


def test_prompts_ask_first_skip_small_talk_and_keep_the_agents_name():
    p = candidate_chat.PROMPT
    assert "Mau saya teruskan ke tim HR" in p and "offer_hr=true" in p and "Pujian, basa-basi" in p and "USD" in p
    assert "Jangan memakai nama, peran" in p and "Jangan memakai nama, peran" in candidate_chat.SCHEDULE_PROMPT
    assert "Mau saya teruskan ke tim HR" in chat_apply.PROMPT and "asked_for_hr" in chat_apply.PROMPT
    assert [bool(candidate_chat._YES_HR.match(t)) for t in ("ya", "boleh kak", "iya dong", "ya tapi gajinya?", "tidak")] == \
        [True, True, True, False, False]


def test_the_slot_list_is_never_shown_twice():
    said = "Iya, Kak. Silakan pilih jadwal wawancara: 1) Sab 12 Des, 10.00 WIB.\n2) Min 13 Des, 09.00 WIB"
    assert candidate_chat._SLOT_TEXT.sub("", said).rstrip() == "Iya, Kak. Silakan pilih jadwal wawancara:"
