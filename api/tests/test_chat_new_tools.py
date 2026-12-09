"""The assistant's 6 Dec 2026 tools: interview slots, cancelling or moving an interview, a message to a candidate, an
interview result, the day's to-do, the unknown-sender inbox, channels, AI costs and time in each step."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, email
from app.pipeline import runner
from tests.test_chat_actions import _call, _card, _confirm
from tests.test_chat_more_tools import _answers
from app.chat.routes import _tell_agent as _REAL_TELL_AGENT  # imported before conftest's autouse fixture replaces it

WIB = timezone(timedelta(hours=7))


async def _booked(client, app_id, scripted_chat, sent_confirmations) -> dict:
    """Screened, confirmed, approved and booked into the job's first free slot, as a chat booking does."""
    await runner.run_screening(app_id)
    _, _, card = await _card(client, scripted_chat, _call("request_confirmation", {"application_ids": [app_id]}))
    await _confirm(client, card["id"])
    token = sent_confirmations[-1][1].rsplit("/", 1)[1]
    await client.post(f"/confirm/{token}", json={"interest": True, "salary_min": 5_000_000, "salary_max": None,
                                                 "domicile": "Bekasi", "start_date_text": "Segera"})
    _, _, card = await _card(client, scripted_chat, _call("approve_candidates", {"application_ids": [app_id]}))
    await _confirm(client, card["id"])
    job_id = str((await db.get_application(app_id))["job_id"])
    slot = (await db.free_slots(job_id))[0]
    await db.book_slot(slot["id"], app_id)
    await db.upsert_interview(app_id, f"slot-{slot['id']}", slot["start_at"], slot["end_at"], None)
    await runner.resume(app_id, "booked", None)
    await asyncio.gather(*runner._tasks)
    assert (await db.get_application(app_id))["stage"] == "interview_booked"
    return slot


async def test_slots_are_listed_and_added_by_card(client, as_user, hr_user, app_id, scripted_chat):
    job_id = str((await db.get_application(app_id))["job_id"])
    as_user(hr_user)
    [listed] = await _answers(client, scripted_chat, _call("list_interview_slots", {"job_id": job_id}))
    assert len(listed["slots"]) == 3 and all(s["taken_by"] is None and s["start"].endswith("WIB") for s in listed["slots"])
    [past] = await _answers(client, scripted_chat, _call("add_interview_slots", {"job_id": job_id, "slots": [{"date": "2020-01-01", "time": "10:00"}]}))
    assert "past" in past["error"]
    day = (datetime.now(WIB) + timedelta(days=10)).strftime("%Y-%m-%d")
    slots = [{"date": day, "time": "10:00"}, {"date": day, "time": "14:00", "minutes": 45}, {"date": day, "time": "10:00"}]
    _, _, card = await _card(client, scripted_chat, _call("add_interview_slots", {"job_id": job_id, "slots": slots}))
    assert card["kind"] == "add_slots" and len(card["items"]) == 2 and len(await db.job_slots(job_id)) == 3  # a card only
    result = (await _confirm(client, card["id"])).json()["result"]
    assert len(result["done"]) == 2 and len(await db.job_slots(job_id)) == 5


async def test_move_an_interview_frees_its_slot_and_sends_new_times(
    client, as_user, hr_user, app_id, scripted_chat, sent_confirmations, sent_invites, sent_reminders
):
    as_user(hr_user)
    slot = await _booked(client, app_id, scripted_chat, sent_confirmations)
    sent_before = len(sent_invites) + len(sent_reminders)
    _, _, card = await _card(client, scripted_chat, _call("cancel_interview", {"application_id": app_id, "reschedule": True}))
    assert card["kind"] == "cancel_interview" and card["summary"].startswith("Geser wawancara")
    result = (await _confirm(client, card["id"])).json()["result"]
    assert result["done"] == [app_id], result
    assert (await db.latest_interview(app_id))["status"] == "cancelled"
    assert slot["id"] in {s["id"] for s in await db.free_slots(str((await db.get_application(app_id))["job_id"]))}
    assert len(sent_invites) + len(sent_reminders) == sent_before + 1
    [again] = await _answers(client, scripted_chat, _call("cancel_interview", {"application_id": app_id, "reschedule": False}))
    assert "not booked" in again["error"]


async def test_interview_result_adds_notes_and_rejects(client, as_user, hr_user, app_id, scripted_chat, sent_confirmations):
    as_user(hr_user)
    await _booked(client, app_id, scripted_chat, sent_confirmations)
    await db.set_interview(str((await db.latest_interview(app_id))["id"]), notes="Catatan awal")
    [unfair] = await _answers(client, scripted_chat, _call("record_interview_result", {"application_id": app_id, "result": "reject", "notes": "Sudah menikah"}))
    assert "protected" in unfair["error"]
    args = {"application_id": app_id, "result": "reject", "notes": "Belum paham laporan konsolidasi"}
    _, _, card = await _card(client, scripted_chat, _call("record_interview_result", args))
    assert "tidak lanjut" in card["summary"] and (await db.get_application(app_id))["stage"] == "interview_booked"
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
    assert (await db.latest_interview(app_id))["notes"] == "Catatan awal\n\nBelum paham laporan konsolidasi"
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"


async def test_a_message_shows_the_full_text_then_goes_out_and_is_in_the_conversation(
    client, as_user, hr_user, app_id, scripted_chat, monkeypatch
):
    mails = []

    async def fake(to, subject, body, *a, **k):
        mails.append((to, subject, body))
    monkeypatch.setattr(email, "send_email", fake)
    await runner.run_screening(app_id)
    as_user(hr_user)
    text = "Halo Kak Ani, apakah bisa mulai bekerja awal Januari?"
    _, _, card = await _card(client, scripted_chat, _call("send_candidate_message", {"application_id": app_id, "text": text}))
    assert card["kind"] == "send_message" and card["summary"].endswith(text) and mails == []
    assert "(Finance Manager)?" in card["summary"]  # the job title next to the name: a wrong position name shows
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
    assert len(mails) == 1 and mails[0][2] == text
    async with db.pool.connection() as conn:  # HR's words (marked), but the agent keeps the conversation
        row = await (await conn.execute("select e.sent_by, c.conversation from email_messages e join applications a "
                                        "on a.id = e.application_id left join candidates c on c.id = a.candidate_id "
                                        "where e.direction = 'out'")).fetchone()
    assert row["sent_by"] == "hr" and row["conversation"] in (None, "agent")
    [convo] = await _answers(client, scripted_chat, _call("get_conversation", {"application_id": app_id}))
    assert convo["messages"][-1]["text"] == text and convo["messages"][-1]["from"] == "company"


async def test_an_unknown_sender_is_tied_to_a_candidate(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    phone = "+6281299990001"
    await db.log_whatsapp("in", phone, "Halo, saya Ani, sudah kirim CV")
    try:
        as_user(hr_user)
        [inbox] = await _answers(client, scripted_chat, _call("unmatched_messages", {}))
        assert any(s["sender"] == phone for s in inbox["senders"])
        _, _, card = await _card(client, scripted_chat, _call("link_message", {"channel": "whatsapp", "sender": "0812-9999-0001", "application_id": app_id}))
        assert card["kind"] == "link_contact" and phone in card["summary"]
        assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
        assert (await db.get_application(app_id))["phone_e164"] == phone
        [inbox] = await _answers(client, scripted_chat, _call("unmatched_messages", {}))
        assert all(s["sender"] != phone for s in inbox["senders"])
    finally:
        async with db.pool.connection() as conn:
            await conn.execute("delete from whatsapp_messages where phone_e164 = %s", (phone,))


async def test_read_tools_answer_in_plain_shapes(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    await db.set_setting("channel_status", {"whatsapp": {"ok": False, "detail": "Sesi terputus"},
                                            "email_send": {"ok": True, "detail": "ok"}, "email_receive": {"ok": None, "detail": "?"}}, None)
    as_user(hr_user)
    todo, stages, costs, channels = await _answers(
        client, scripted_chat, _call("my_todo", {}), _call("time_in_stage", {}), _call("ai_costs", {}), _call("channel_status", {}))
    assert todo["channel_problems"] == ["WhatsApp: Sesi terputus"] and todo["interviews_today"] == []
    [row] = stages
    assert row["stage"] == "needs_review" and row["stage_words"] == "menunggu tinjauan HR" and row["count"] == 1
    assert costs["jobs"][0]["total"].startswith("Rp ")
    assert channels["WhatsApp"]["ok"] is False


def test_the_ceo_reads_but_gets_no_new_action():
    from app.chat.agent import tools_for
    names = {t.name for t in tools_for("ceo")}
    assert {"my_todo", "get_conversation", "list_interview_slots", "channel_status", "ai_costs", "time_in_stage"} <= names
    assert not names & {"add_interview_slots", "cancel_interview", "send_candidate_message", "record_interview_result", "link_message"}


async def test_settings_without_secrets_change_by_card(client, as_user, hr_user, scripted_chat, monkeypatch):
    from app import candidate_chat, company
    from app.config import settings
    monkeypatch.setattr(settings, "company_name", settings.company_name)  # restored after: other tests read it
    await db.set_setting(company.KEY, {"name": "PT Lama", "logo": "aGk=", "logo_type": "image/png"}, None)
    company.apply(await db.get_setting(company.KEY))
    as_user(hr_user)
    [now] = await _answers(client, scripted_chat, _call("app_settings", {}))
    assert now == {"company_name": "PT Lama", "empty_name_uses_default": False, "has_logo": True, "auto_reply_unknown": True}
    [none] = await _answers(client, scripted_chat, _call("update_app_settings", {}))
    assert "Nothing to change" in none["error"]
    _, _, card = await _card(client, scripted_chat, _call("update_app_settings", {"company_name": "  PT  Baru ", "auto_reply_unknown": False}))
    assert card["kind"] == "app_settings" and '"PT Baru"' in card["summary"] and "mati" in card["summary"]
    assert settings.company_name == "PT Lama"  # a card only
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == ["settings"]
    assert settings.company_name == "PT Baru" and (await db.get_setting(company.KEY))["logo"] == "aGk="  # logo kept
    assert await candidate_chat.stranger_replies_on() is False


def test_the_ceo_cannot_change_settings():
    from app.chat.agent import tools_for
    names = {t.name for t in tools_for("ceo")}
    assert "app_settings" in names and "update_app_settings" not in names


async def test_a_position_that_is_not_an_open_job_is_never_offered(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    as_user(hr_user)
    offer = {"application_id": app_id, "text": "Halo Kak Ani, mau jadi Manager Gudang?", "position": "Manager Gudang"}
    [missing] = await _answers(client, scripted_chat, _call("send_candidate_message", offer))
    assert 'no job "Manager Gudang"' in missing["error"] and "draft_job_description" in missing["error"]
    async with db.pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from pending_actions")).fetchone())["n"] == 0  # no card
    from app.ai.schemas import Checklist, ChecklistItem
    draft = await db.create_job("Manager Gudang", "Gudang", "Teliti",
                                Checklist(items=[ChecklistItem(id="m1", kind="must", text="Gudang")], excluded=[]), None)
    [still_draft] = await _answers(client, scripted_chat, _call("send_candidate_message", offer))
    assert "still a draft" in still_draft["error"]
    await db.lock_job(str(draft["id"]))  # opened: now the offer may go out
    _, _, card = await _card(client, scripted_chat, _call("send_candidate_message", offer))
    assert card["kind"] == "send_message"
    own = {"application_id": app_id, "text": "Halo Kak Ani, soal posisi Finance Manager.", "position": "finance manager"}
    _, _, card = await _card(client, scripted_chat, _call("send_candidate_message", own))  # their own job: always fine
    assert card["kind"] == "send_message"


async def test_a_changed_card_replaces_the_one_still_waiting_in_the_same_chat(client, as_user, hr_user, scripted_chat, monkeypatch):
    """6 Dec 2026: "tambahkan lagi …" before Confirm gives the corrected card, and the old one shows as replaced."""
    from langchain_core.messages import AIMessage
    from tests.test_chat_actions import _stub_checklist
    from tests.test_chat_api import _session, sse
    _stub_checklist(monkeypatch)
    first = _call("draft_job_description", {"title": "Manager Gudang", "kualifikasi": "- Memimpin tim gudang\n• Paham stok", "persona": "1. Mengawasi gudang"})
    second = _call("draft_job_description", {"title": "Manager Gudang", "kualifikasi": "- Memimpin tim gudang\n- Paham ERP", "persona": "Mengawasi gudang"}, "call_2")
    scripted_chat(AIMessage(content="", tool_calls=[first]), AIMessage(content="Kartu siap."),
                  AIMessage(content="", tool_calls=[second]), AIMessage(content="Kartu diperbarui."))
    as_user(hr_user)
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "buat draf manager gudang"})
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "tambahkan lagi bisa ERP"})
    async with db.pool.connection() as conn:
        rows = await (await conn.execute("select status, result, payload from pending_actions order by created_at")).fetchall()
    assert [r["status"] for r in rows] == ["cancelled", "pending"]
    assert rows[0]["result"] == {"error": "Diganti kartu baru di bawah"}
    assert [i["label"] for i in rows[1]["payload"]["items"]][:2] == ["Memimpin tim gudang", "Paham ERP"]  # no "- " left
    assert rows[0]["payload"]["persona"] == "Mengawasi gudang"  # "1. " gone too


async def test_after_jalankan_or_abaikan_the_agent_answers_in_the_chat(client, as_user, hr_user, app_id, scripted_chat, monkeypatch):
    """6 Dec 2026: the agent hears how a card went and answers (the result, the next step); the notice itself is hidden."""
    import asyncio
    from langchain_core.messages import AIMessage, HumanMessage
    from app.chat import routes
    from tests.test_chat_api import _session, sse
    monkeypatch.setattr(routes, "_tell_agent", _REAL_TELL_AGENT)
    await runner.run_screening(app_id)
    call = _call("reject_candidates", {"application_ids": [app_id], "reason": "Gaji di luar budget"})
    model = scripted_chat(AIMessage(content="", tool_calls=[call]), AIMessage(content="Kartu siap."),
                          AIMessage(content="Sudah: 1 kandidat masuk Kabar penolakan. Kirim kabarnya sekarang?"))
    as_user(hr_user)
    sid = await _session(client)
    events = await sse(client, f"/chat/sessions/{sid}/messages", {"text": "tolak Ani"})
    [card] = [e["card"] if "card" in e else {k: v for k, v in e.items() if k != "event"} for e in events if e["event"] == "card"]
    assert (await _confirm(client, card["id"])).json()["status"] == "done"
    await asyncio.wait_for(asyncio.gather(*routes._running), 5)
    notice = [m for m in model.calls[-1] if isinstance(m, HumanMessage)][-1].content
    assert notice.startswith("[Hasil kartu] HR menekan Jalankan") and "Berhasil: 1" in notice
    entries = (await client.get(f"/chat/sessions/{sid}")).json()["entries"]
    assert [e["type"] for e in entries] == ["user", "card", "assistant", "assistant"]  # the notice is not shown
    assert entries[-1]["text"].startswith("Sudah: 1 kandidat")


async def test_list_jobs_shows_drafts_so_the_agent_can_open_one(client, as_user, hr_user, app_id, scripted_chat):
    """6 Dec 2026: a draft made by card was invisible to the agent (pipeline_status lists open jobs only)."""
    from app.ai.schemas import Checklist, ChecklistItem
    draft = await db.create_job("Manager Gudang", "Gudang", "Teliti",
                                Checklist(items=[ChecklistItem(id="m1", kind="must", text="Gudang")], excluded=[]), None)
    as_user(hr_user)
    [jobs] = await _answers(client, scripted_chat, _call("list_jobs", {}))
    by_title = {j["title"]: j for j in jobs}
    assert by_title["Manager Gudang"]["status"] == "draft" and by_title["Manager Gudang"]["job_id"] == str(draft["id"])
    assert by_title["Finance Manager"]["status"] == "open" and by_title["Finance Manager"]["candidates"] == 1
