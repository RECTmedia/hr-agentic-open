"""Decisions 5 Dec 2026: the agent approves without HR when the job's information says so; invites list interview
slots HR enters in the app (and wait when there are none); candidates pick a slot by WhatsApp or email."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import activity, candidate_chat, db, email, notify
from app.ai import decide
from app.config import settings
from app.pipeline import runner
from tests.conftest import stage_path
from tests.test_auto_advance import _answered, _job, daytime  # noqa: F401 - daytime is a fixture


def _verdict(approve: bool, reason: str):
    class Fake:
        async def ainvoke(self, _messages):
            return decide.Verdict(approve=approve, reason=reason)
    return lambda _schema: Fake()


async def test_the_agent_approves_what_code_leaves_open(client, app_id, daytime, sent_confirmations, sent_invites, monkeypatch):
    monkeypatch.setattr(decide, "structured", _verdict(True, "Syarat jelas terpenuhi dan gaji sesuai"))
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations, domicile="Surabaya")  # differs from the job: not Fit 100%, so the agent decides
    a = await db.get_application(app_id)
    assert a["stage"] == "interview_invited" and len(sent_invites) == 1
    assert a["decision_note"] == "Disahkan otomatis: Syarat jelas terpenuhi dan gaji sesuai"
    assert {"role": "Agent HR", "text": a["decision_note"]} in [{k: s[k] for k in ("role", "text")} for s in await activity.trail(app_id)]


async def test_the_agent_can_leave_it_to_hr_and_never_overrides_a_guardrail(client, app_id, daytime, sent_confirmations, sent_invites, monkeypatch):
    monkeypatch.setattr(decide, "structured", _verdict(False, "Domisili jauh dari lokasi"))
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations, domicile="Surabaya")
    assert await runner.paused_step(app_id) == "hr_approve" and sent_invites == []
    assert (await db.get_application(app_id))["decision_note"] == "Perlu keputusan HR: Domisili jauh dari lokasi"
    assert any(s["text"] == "Perlu keputusan HR: Domisili jauh dari lokasi" for s in await activity.trail(app_id))
    called = []
    monkeypatch.setattr(decide, "structured", lambda s: called.append(s))
    d = await decide.decide({"lane": "rekomendasi_kuat", "answer": {"interest": True, "wants_hr": True}}, {}, None)
    assert (d.approve, d.reason, called) == (False, "Kandidat minta bicara dengan HR", [])  # guardrail: no model asked


async def test_no_slot_holds_the_invite_and_adding_one_sends_it(client, app_id, hr_user, as_user, daytime, sent_confirmations, sent_invites):
    await _job(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("delete from interview_slots")
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations)  # fit: approved, but nothing to offer yet
    a = await db.get_application(app_id)
    assert a["stage"] == "shortlisted" and sent_invites == [] and await runner.paused_step(app_id) == "wait_next_stage"
    as_user(hr_user)
    start = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)
    r = await client.post(f"/jobs/{a['job_id']}/slots", json={"start_at": start.isoformat(), "minutes": 45})
    assert r.status_code == 201 and r.json()["invites_sent"] == 1
    await asyncio.gather(*runner._tasks)
    assert (await db.get_application(app_id))["stage"] == "interview_invited" and len(sent_invites) == 1
    assert (await client.post(f"/jobs/{a['job_id']}/slots", json={"start_at": start.isoformat()})).status_code == 409  # same time twice
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert (await client.post(f"/jobs/{a['job_id']}/slots", json={"start_at": past})).status_code == 422


class _Chan:
    def __init__(self, app_id: str, stage: str = "interview_invited"):
        self.said: list[str] = []
        self.app_id, self.stage = app_id, stage

    def channel(self) -> candidate_chat.Channel:
        async def say(text, _app):
            self.said.append(text)

        async def apps(_stages):
            row = await db.get_application(self.app_id)
            return [{"application_id": self.app_id, "stage": row["stage"], "job_title": row["job_title"]}]

        async def none(*_a):
            return None

        async def history():
            return []
        return candidate_chat.Channel("WhatsApp", "+6281200000000", say=say, say_stop=say, apps=apps, history=history,
                                      last_app=none, attach=none, opt_out=none, opt_in=none, opted_out=none)


async def _invited(client, app_id, sent_confirmations) -> None:
    await _job(app_id)
    await runner.run_screening(app_id)
    await _answered(client, app_id, sent_confirmations)
    assert (await db.get_application(app_id))["stage"] == "interview_invited"


async def test_a_candidate_books_a_slot_by_replying_its_number(client, app_id, daytime, sent_confirmations, sent_invites):
    await _invited(client, app_id, sent_confirmations)
    slots = await db.free_slots(str((await db.get_application(app_id))["job_id"]))
    chan = _Chan(app_id)
    await candidate_chat.converse(chan.channel(), "2")
    await asyncio.gather(*runner._tasks)
    assert "terjadwal" in chan.said[-1]
    interview = await db.latest_interview(app_id)
    assert interview["calcom_uid"] == f"slot-{slots[1]['id']}" and (await stage_path(app_id))[-1] == "interview_booked"
    assert any(s["text"].startswith("kandidat memilih jadwal lewat chat") for s in await activity.trail(app_id))
    async with db.pool.connection() as conn:
        n = (await (await conn.execute("select count(*) as n from ai_runs where application_id = %s and step = 'brief'", (app_id,))).fetchone())["n"]
    assert n == 1


async def test_two_candidates_never_get_the_same_slot(app_id):
    job_id = str((await db.get_application(app_id))["job_id"])
    other = await db.create_application(job_id, f"{job_id}/b.pdf", "b.pdf", "application/pdf")
    slot = (await db.free_slots(job_id))[0]
    a, b = await asyncio.gather(db.book_slot(slot["id"], app_id), db.book_slot(slot["id"], other))
    assert sum(x is not None for x in (a, b)) == 1


def test_messages_list_slots_and_say_reply_works_only_when_it_does(monkeypatch):
    slots = [{"start_at": datetime(2026, 12, 8, 3, tzinfo=timezone.utc)}, {"start_at": datetime(2026, 12, 9, 7, tzinfo=timezone.utc)}]
    wa = notify.invite_text("Ani Putri", "Admin", slots)
    assert "1) Sel 8 Des, 10.00 WIB" in wa and "2) Rab 9 Des, 14.00 WIB" in wa and "nomor jadwal" in wa
    monkeypatch.setattr(settings, "email_reply_to", "")
    assert "Balas email" not in email._how_to_pick(None) and email._reply_line() == ""
    monkeypatch.setattr(settings, "email_reply_to", "balas@example.com")
    assert "Balas email ini dengan nomor jadwal" in email._how_to_pick("https://cal.com/x") and "tanpa mengisi form" in email._reply_line()


def test_the_confirmation_agent_no_longer_asks_about_interview_times():
    assert "waktu wawancara yang cocok" not in candidate_chat.PROMPT and "JANGAN menanyakan kapan kandidat bisa wawancara" in candidate_chat.PROMPT
    assert "interview_availability" not in candidate_chat.Fields.model_fields


def test_the_agent_approves_what_is_reasonable_not_only_100_percent():
    """Decision 5 Dec 2026: before the interview link goes out, reasonable is enough; code's guardrails stay first."""
    assert "tidak harus cocok 100%" in decide.PROMPT and "masuk akal" in decide.PROMPT
    assert "HANYA jika" not in decide.PROMPT


async def test_a_slot_picked_by_chat_gets_no_manual_meeting_link(client, app_id, hr_user, as_user, daytime, sent_confirmations, sent_invites):
    """Owner, 5 Dec 2026: meeting links come only from Cal.com; HR no longer types a Meet or Zoom link for the job."""
    await _invited(client, app_id, sent_confirmations)
    job_id = str((await db.get_application(app_id))["job_id"])
    async with db.pool.connection() as conn:  # a link saved before the input was removed is ignored too
        await conn.execute("update jobs set meeting_link = 'https://meet.google.com/abc-defg-hij' where id = %s", (job_id,))
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/meeting-link", json={"url": "https://meet.google.com/abc-defg-hij"})
    assert r.status_code in (404, 405)
    assert "meeting_link" not in (await client.get(f"/jobs/{job_id}/slots")).json()
    chan = _Chan(app_id)
    await candidate_chat.converse(chan.channel(), "1")
    await asyncio.gather(*runner._tasks)
    assert "terjadwal" in chan.said[-1] and "meet.google.com" not in chan.said[-1]
    assert (await db.latest_interview(app_id))["meeting_url"] is None


async def test_a_slot_is_freed_when_its_candidate_leaves_the_interview(app_id):
    """8 Dec 2026: the slot kept "Dipilih: <name>" after the candidate withdrew; now it is free again."""
    job_id = str((await db.get_application(app_id))["job_id"])
    slot = (await db.free_slots(job_id))[0]
    await db.set_stage(app_id, "interview_invited")
    assert await db.book_slot(slot["id"], app_id)
    await db.set_stage(app_id, "interview_booked")  # booked: still theirs
    assert slot["id"] not in [s["id"] for s in await db.free_slots(job_id)]
    await db.set_stage(app_id, "withdrawn")
    assert slot["id"] in [s["id"] for s in await db.free_slots(job_id)]
