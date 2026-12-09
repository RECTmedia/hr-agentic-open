"""The assistant's newer cards: reject any chosen candidate, ask/approve/invite, rejection notices, job settings,
open/close a job, add a contact. Each only makes a card; Confirm runs it the way the board's buttons do."""
import json

from langchain_core.messages import AIMessage, ToolMessage

from app import db
from app.chat import agent as chat_agent
from app.pipeline import runner
from tests.conftest import _open_job, _screen
from tests.test_chat_actions import _call, _card, _confirm
from tests.test_chat_api import _session, sse


async def _answers(client, scripted_chat, *calls) -> list[dict]:
    model = scripted_chat(AIMessage(content="", tool_calls=[{**c, "id": f"c{i}"} for i, c in enumerate(calls)]), AIMessage(content="ok"))
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "tolong"})
    return [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]


async def test_reject_any_chosen_candidate_with_hrs_reason(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)  # Rekomendasi kuat: bulk_reject would refuse it
    as_user(hr_user)
    [err] = await _answers(client, scripted_chat, _call("reject_candidates", {"application_ids": [app_id], "reason": "  "}))
    assert "reason" in err["error"]
    _, _, card = await _card(client, scripted_chat, _call("reject_candidates", {"application_ids": [app_id], "reason": "Gaji di luar budget"}))
    assert card["kind"] == "reject_selected" and card["summary"].endswith("Alasan HR: Gaji di luar budget")
    assert (await db.get_application(app_id))["stage"] == "needs_review"  # a card only
    body = (await _confirm(client, card["id"])).json()
    assert body["result"]["done"] == [app_id] and (await db.get_application(app_id))["stage"] == "rejected_pending"


async def test_ask_then_approve_and_invite(client, as_user, hr_user, app_id, scripted_chat, sent_confirmations, sent_invites):
    await runner.run_screening(app_id)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _call("request_confirmation", {"application_ids": [app_id]}))
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
    assert (await db.get_application(app_id))["stage"] == "confirming" and len(sent_confirmations) == 1
    token = sent_confirmations[-1][1].rsplit("/", 1)[1]
    await client.post(f"/confirm/{token}", json={"interest": True, "salary_min": 5_000_000, "salary_max": None,
                                                 "domicile": "Bekasi", "start_date_text": "Segera"})
    _, _, card = await _card(client, scripted_chat, _call("approve_candidates", {"application_ids": [app_id]}))
    assert card["kind"] == "approve" and card["summary"].startswith("Sahkan dan undang wawancara")
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
    assert (await db.get_application(app_id))["stage"] == "interview_invited" and len(sent_invites) == 1


async def test_a_candidate_without_contact_is_skipped_not_fatal(client, as_user, hr_user, pipeline, scripted_chat, screen_sequence):
    screen_sequence(_screen(None), _screen("b@example.com"))
    job = await _open_job()
    a = await db.create_application(job, f"{job}/a.pdf", "a.pdf", "application/pdf")
    b = await db.create_application(job, f"{job}/b.pdf", "b.pdf", "application/pdf")
    await runner.run_screening(a)
    await runner.run_screening(b)
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _call("request_confirmation", {"application_ids": [a, b]}))
    result = (await _confirm(client, card["id"])).json()["result"]
    assert result["done"] == [b] and result["skipped"][0]["id"] == a and "email" in result["skipped"][0]["reason"]


async def test_rejection_notices_go_out_on_confirm(client, as_user, hr_user, app_id, scripted_chat, sent_emails):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "reject", hr_user.id)
    as_user(hr_user)
    job_id = (await db.get_application(app_id))["job_id"]
    _, _, card = await _card(client, scripted_chat, _call("send_rejection_notices", {"job_id": str(job_id)}))
    assert card["kind"] == "notify_rejections" and sent_emails == []
    assert (await _confirm(client, card["id"])).json()["result"]["done"] == [app_id]
    assert len(sent_emails) == 1 and (await db.get_application(app_id))["rejection_sent_at"] is not None


async def test_job_settings_change_only_what_is_given(client, as_user, hr_user, scripted_chat):
    job_id = await _open_job()
    as_user(hr_user)
    [bad] = await _answers(client, scripted_chat, _call("update_job", {"job_id": job_id, "interview_link": "http://x"}))
    assert "https" in bad["error"]
    args = {"job_id": job_id, "salary_max": 9_000_000, "location": "Bekasi", "auto_contact": True, "auto_level": "longgar"}
    _, _, card = await _card(client, scripted_chat, _call("update_job", args))
    assert "gaji tertinggi: 9000000" in card["summary"] and "tingkat otomatis: longgar" in card["summary"]
    await _confirm(client, card["id"])
    job = await db.get_job(job_id)
    assert (job["salary_max"], job["location"], job["auto_advance"], job["auto_level"]) == (9_000_000, "Bekasi", True, "longgar")
    assert job["interview_link"] == "https://cal.com/ceo+hr"  # untouched


async def test_open_a_draft_then_close_it(client, as_user, hr_user, scripted_chat):
    from app.ai.schemas import Checklist, ChecklistItem
    as_user(hr_user)
    draft = await db.create_job("Admin", "Excel", "Rapi", Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[]), None)
    draft_id = str(draft["id"])
    [err] = await _answers(client, scripted_chat, _call("set_job_status", {"job_id": draft_id, "status": "closed"}))
    assert "open job" in err["error"]
    _, _, card = await _card(client, scripted_chat, _call("set_job_status", {"job_id": draft_id, "status": "open"}))
    body = (await _confirm(client, card["id"])).json()
    assert (await db.get_job(draft_id))["status"] == "open" and body["result"]["link"] == f"/jobs/{draft_id}"
    _, _, card = await _card(client, scripted_chat, _call("set_job_status", {"job_id": draft_id, "status": "closed"}))
    await _confirm(client, card["id"])
    assert (await db.get_job(draft_id))["status"] == "closed"


async def test_a_job_with_candidates_in_progress_cannot_be_closed(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)  # waiting for review
    as_user(hr_user)
    job_id = str((await db.get_application(app_id))["job_id"])
    [err] = await _answers(client, scripted_chat, _call("set_job_status", {"job_id": job_id, "status": "closed"}))
    assert "still in progress" in err["error"] and (await db.get_job(job_id))["status"] == "open"


async def test_add_contact_checks_then_saves(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    as_user(hr_user)
    [bad] = await _answers(client, scripted_chat, _call("add_contact", {"application_id": app_id, "phone": "12"}))
    assert "WhatsApp" in bad["error"]
    _, _, card = await _card(client, scripted_chat, _call("add_contact", {"application_id": app_id, "email": "baru@example.org", "phone": "0812 3456 7890"}))
    await _confirm(client, card["id"])
    a = await db.get_application(app_id)
    assert a["email"] == "baru@example.org" and a["phone_e164"] == "+6281234567890"


def test_the_ceo_gets_none_of_the_action_tools():
    names = {t.name for t in chat_agent.tools_for("ceo")}
    assert not names & {"reject_candidates", "request_confirmation", "approve_candidates", "send_rejection_notices",
                        "update_job", "set_job_status", "add_contact", "edit_checklist"}


async def test_settings_are_checked_against_the_jobs_current_values(client, as_user, hr_user, scripted_chat):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set salary_min = 5000000, salary_max = 7000000 where id = %s", (job_id,))
    as_user(hr_user)
    bad = await _answers(client, scripted_chat, _call("update_job", {"job_id": job_id, "salary_min": 8_000_000}),
                         _call("update_job", {"job_id": job_id, "interview_link": "https://cal.com/hr kami"}))
    assert "above the highest" in bad[0]["error"] and "not a valid link" in bad[1]["error"]
    _, _, card = await _card(client, scripted_chat, _call("update_job", {"job_id": job_id, "salary_max": 6_000_000}))
    async with db.pool.connection() as conn:  # the job changes before Confirm
        await conn.execute("update jobs set salary_min = 6500000 where id = %s", (job_id,))
    body = (await _confirm(client, card["id"])).json()
    assert body["result"]["done"] == [] and "Gaji terendah" in body["result"]["skipped"][0]["reason"]


async def test_an_unfair_reason_makes_no_card_and_a_moved_candidate_is_skipped(client, as_user, hr_user, app_id, scripted_chat):
    await runner.run_screening(app_id)
    as_user(hr_user)
    [err] = await _answers(client, scripted_chat, _call("reject_candidates", {"application_ids": [app_id], "reason": "usianya sudah 45 tahun"}))
    assert "protected" in err["error"]
    _, _, card = await _card(client, scripted_chat, _call("reject_candidates", {"application_ids": [app_id], "reason": "Pengalaman kurang"}))
    await runner.resume(app_id, "reject", hr_user.id)  # HR rejected on the board meanwhile
    body = (await _confirm(client, card["id"])).json()
    assert body["result"]["done"] == [] and body["result"]["skipped"][0]["id"] == app_id


async def test_hr_may_approve_and_invite_a_candidate_who_is_not_fit(client, as_user, hr_user, app_id, scripted_chat, sent_confirmations, sent_invites):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    token = sent_confirmations[-1][1].rsplit("/", 1)[1]
    await client.post(f"/confirm/{token}", json={"interest": True, "salary_min": 5_000_000, "salary_max": None,
                                                 "domicile": "Bekasi", "start_date_text": "Segera"})
    as_user(hr_user)
    _, _, card = await _card(client, scripted_chat, _call("approve_candidates", {"application_ids": [app_id]}))
    body = (await _confirm(client, card["id"])).json()  # the test job has no salary or location: not Fit 100%, HR decides
    assert body["result"]["done"] == [app_id] and len(sent_invites) == 1


async def test_edit_a_draft_checklist_by_card(client, as_user, hr_user, scripted_chat):
    from app.ai.schemas import Checklist, ChecklistItem
    as_user(hr_user)
    draft = await db.create_job("CS", "Excel", "Ramah", Checklist(items=[
        ChecklistItem(id="m1", kind="must", text="Excel"), ChecklistItem(id="n1", kind="nice", text="Bahasa Inggris")], excluded=[]), None)
    job_id = str(draft["id"])
    [read] = await _answers(client, scripted_chat, _call("job_checklist", {"job_id": job_id}))
    assert [i["id"] for i in read["items"]] == ["m1", "n1"] and read["status"] == "draft"
    bad = await _answers(client, scripted_chat,
                         _call("edit_checklist", {"job_id": job_id, "remove_ids": ["x9"]}),
                         _call("edit_checklist", {"job_id": job_id, "add": [{"kind": "must", "text": "Usia maksimal 30 tahun"}]}),
                         _call("edit_checklist", {"job_id": job_id, "add": [{"kind": "interview", "text": "Sabar"}]}))
    assert "x9" in bad[0]["error"] and "protected" in bad[1]["error"] and "interview_question" in bad[2]["error"]
    _, _, card = await _card(client, scripted_chat, _call("edit_checklist", {
        "job_id": job_id, "remove_ids": ["n1"], "add": [{"kind": "must", "text": "Domisili Semarang"}]}))
    assert card["kind"] == "edit_checklist" and "tambah 1: Domisili Semarang" in card["summary"] and "hapus 1: Bahasa Inggris" in card["summary"]
    assert [i["id"] for i in (await db.get_job(job_id))["checklist"]["items"]] == ["m1", "n1"]  # a card only
    body = (await _confirm(client, card["id"])).json()
    items = (await db.get_job(job_id))["checklist"]["items"]
    assert [(i["id"], i["text"]) for i in items] == [("m1", "Excel"), ("m2", "Domisili Semarang")]
    assert body["result"]["link"] == f"/jobs/new?id={job_id}"


async def test_a_locked_or_changed_checklist_is_not_overwritten(client, as_user, hr_user, scripted_chat):
    as_user(hr_user)
    job_id = await _open_job()
    [err] = await _answers(client, scripted_chat, _call("edit_checklist", {"job_id": job_id, "remove_ids": ["m1"]}))
    assert "draft" in err["error"]
