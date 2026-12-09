import json
import re

from langchain_core.messages import AIMessage

from app import db
from app.chat.agent import SYSTEM_PROMPT, agent_for
from app.chat.tools import READ_TOOLS
from app.reports import pick
from tests.conftest import _open_job
from tests.test_chat_api import _session, sse, tokens
from tests.test_report_data import _apply

NOT_ENOUGH = "Finalis belum cukup: sahkan minimal 2 kandidat Siap wawancara dulu."


def _call(name: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": "call_1"}])


class Stub:
    def __init__(self, answer):
        self.answer = answer

    async def ainvoke(self, messages):
        return self.answer


async def _two_finalists() -> str:
    job_id = await _open_job()
    for name, score in (("Ani", 80), ("Budi", 60)):
        await _apply(job_id, name, "shortlisted", skills_score=score)
    return job_id


async def _ask(client, sid: str, text: str = "Buat laporan") -> list[dict]:
    return await sse(client, f"/chat/sessions/{sid}/messages", {"text": text})


async def test_report_tool_emits_a_report_event_and_entry(client, as_user, hr_user, scripted_chat, monkeypatch):
    monkeypatch.setattr(pick, "_cache", {})
    monkeypatch.setattr(pick, "_picker", lambda: Stub(RuntimeError("down")))  # no pick: the report still comes
    job_id = await _two_finalists()
    model = scripted_chat(_call("make_report", kind="finalists", job_id=job_id), AIMessage(content="Dua finalis."))
    as_user(hr_user)
    sid = await _session(client)
    events = await _ask(client, sid)
    report = next(e for e in events if e["event"] == "report")
    assert report["kind"] == "finalists" and report["job_id"] == job_id and report["title"] == "Perbandingan finalis"
    assert report["filename_pdf"].startswith("Perbandingan finalis, ") and report["filename_pdf"].endswith(".pdf")
    assert report["filename_xlsx"].endswith(".xlsx")
    assert tokens(events) == "Dua finalis." and events[-1]["event"] == "done"
    facts = json.loads(model.calls[1][-1].content)["facts"]
    assert [f["name"] for f in facts["finalists"]] == ["Ani.pdf", "Budi.pdf"]
    entries = (await client.get(f"/chat/sessions/{sid}")).json()["entries"]
    assert [e["type"] for e in entries] == ["user", "report", "assistant"]
    assert entries[1]["report"] == {k: v for k, v in report.items() if k != "event"}


async def test_attention_report_has_no_job_and_counts_in_facts(client, as_user, ceo_user, scripted_chat):
    job_id = await _open_job()
    await _apply(job_id, "Ani")
    model = scripted_chat(_call("make_report", kind="attention"), AIMessage(content="Ringkas."))
    as_user(ceo_user)
    sid = await _session(client)
    report = next(e for e in await _ask(client, sid) if e["event"] == "report")
    assert report["kind"] == "attention" and report["job_id"] is None and report["title"] == "Perlu perhatian"
    assert report["filename_xlsx"].startswith("Perlu perhatian, 20")
    assert "jobs" in json.loads(model.calls[1][-1].content)["facts"]


async def test_finalist_pick_is_labelled_and_shared_with_the_download(client, as_user, hr_user, scripted_chat, monkeypatch):
    monkeypatch.setattr(pick, "_cache", {})
    job_id = await _two_finalists()

    async def fake(report):
        return pick.PickOutcome({"application_id": "x", "name": "Ani", "reasons": [{"text": "r", "evidence": "e"}], "risks": ["k"]}, None)

    monkeypatch.setattr(pick, "make_pick", fake)
    model = scripted_chat(_call("make_report", kind="finalists", job_id=job_id), AIMessage(content="ok"))
    as_user(hr_user)
    await _ask(client, await _session(client))
    facts = json.loads(model.calls[1][-1].content)["facts"]
    assert facts["pick"] == {"label": "Saran AI", "name": "Ani", "reasons": [{"text": "r", "evidence": "e"}], "risks": ["k"]}


async def test_report_tool_refuses_too_few_finalists(client, as_user, hr_user, scripted_chat):
    job_id = await _open_job()
    await _apply(job_id, "Solo", "shortlisted")
    model = scripted_chat(_call("make_report", kind="finalists", job_id=job_id), AIMessage(content="Belum bisa."))
    as_user(hr_user)
    events = await _ask(client, await _session(client))
    assert not [e for e in events if e["event"] == "report"]
    assert json.loads(model.calls[1][-1].content) == {"error": NOT_ENOUGH}


async def test_report_tool_refuses_a_missing_job(client, as_user, hr_user, scripted_chat):
    model = scripted_chat(_call("make_report", kind="finalists", job_id="0b5e2c1a-7d3f-4e8a-9c6b-1f2e3d4c5b6a"), AIMessage(content="x"))
    as_user(hr_user)
    events = await _ask(client, await _session(client))
    assert not [e for e in events if e["event"] == "report"]
    assert "error" in json.loads(model.calls[1][-1].content)


async def test_finalist_report_without_a_job_asks_for_one(client, as_user, hr_user, scripted_chat):
    model = scripted_chat(_call("make_report", kind="finalists"), AIMessage(content="Which job?"))
    as_user(hr_user)
    events = await _ask(client, await _session(client))
    assert not [e for e in events if e["event"] == "report"]
    assert json.loads(model.calls[1][-1].content) == {
        "error": "A finalist comparison needs a job_id: ask which job, or get it from pipeline_status."
    }


async def test_cancelled_tool_message_is_dropped_from_entries(client, as_user, hr_user, scripted_chat):
    scripted_chat(_call("pipeline_status"), AIMessage(content="Belum ada."))
    as_user(hr_user)
    sid = await _session(client)
    await _ask(client, sid)
    assert [e["type"] for e in (await client.get(f"/chat/sessions/{sid}")).json()["entries"]] == ["user", "assistant"]


async def test_pass_rates_tool_returns_note_lines(client, as_user, hr_user, scripted_chat):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        job = await (await conn.execute("select checklist from jobs where id = %s", (job_id,))).fetchone()
        must = next(i for i in job["checklist"]["items"] if i["kind"] == "must")
    for n in range(20):
        await _apply(job_id, f"c{n}", screen=json.dumps({"results": [{"item_id": must["id"], "status": "met" if n == 0 else "not_met"}]}))
    model = scripted_chat(_call("checklist_pass_rates", job_id=job_id), AIMessage(content="ok"))
    as_user(hr_user)
    await _ask(client, await _session(client))
    out = json.loads(model.calls[1][-1].content)
    assert out["screened"] == 20 and out["items"][0]["pct"] == 5
    assert out["note_lines"] == [
        f'Sedikit CV yang memenuhi "{must["text"]}": 1 dari 20 yang dinilai (5%). Kalau tidak mutlak, pertimbangkan menjadikannya nilai tambah.'
    ]


async def test_pass_rates_tool_missing_job(client, as_user, hr_user, scripted_chat):
    model = scripted_chat(_call("checklist_pass_rates", job_id="nope"), AIMessage(content="x"))
    as_user(hr_user)
    await _ask(client, await _session(client))
    assert "error" in json.loads(model.calls[1][-1].content)


async def test_latest_screenings_newest_first_with_email_flag(client, as_user, hr_user, scripted_chat):
    job_id = await _open_job()
    a = await _apply(job_id, "old", "needs_review", skills_score=70, recommendation="shortlist",
                     screen=json.dumps({"contact": {"name": "Ani", "email": "ani@example.com", "phone": "0812"}, "profile": {"skills": ["x"]}}))
    b = await _apply(job_id, "new", "shortlisted", skills_score=50, recommendation="maybe")
    await db.set_candidate_email(b, "budi@example.com")  # only candidates.email counts, as on the board
    async with db.pool.connection() as conn:
        await conn.execute("update applications set created_at = now() - interval '1 day' where id = %s", (a,))
    model = scripted_chat(_call("latest_screenings", job_id=job_id, limit=500), AIMessage(content="ok"))
    as_user(hr_user)
    await _ask(client, await _session(client))
    raw = model.calls[1][-1].content
    rows = json.loads(raw)
    assert [r["application_id"] for r in rows] == [b, a]
    assert rows[0] == {
        "application_id": b, "name": "new.pdf", "stage": "shortlisted", "lane": None, "recommendation": "maybe", "skills_score": 50, "has_email": True,
    }
    assert rows[1]["name"] == "Ani" and rows[1]["has_email"] is False  # an email only in the screen is no email
    assert "0812" not in raw and "ani@example.com" not in raw and "budi@example.com" not in raw and "profile" not in raw


def test_the_prompt_has_the_report_rule():
    assert "When the user asks for a report, call make_report and reply with a 2-3 line summary; the download card appears by itself." in SYSTEM_PROMPT.replace("–", "-")


async def test_ceo_agent_still_has_no_action_tools(scripted_chat):
    scripted_chat()
    built = set(agent_for("ceo").nodes["tools"].bound.tools_by_name)
    assert built == {t.name for t in READ_TOOLS}
    assert {"make_report", "checklist_pass_rates", "latest_screenings"} <= built
    assert not built & {"bulk_reject", "prepare_rejection_groups", "chase_followups", "draft_job_description", "add_to_job", "upload_cvs"}
