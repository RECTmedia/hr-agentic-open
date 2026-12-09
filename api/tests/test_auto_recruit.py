"""Decision 5 Dec 2026: "cari 1 kandidat <posisi>" with no job yet. One card creates the job with the checklist HR saw,
opens it and pulls portal CVs; the automatic path does the rest."""
import json

from langchain_core.messages import AIMessage, ToolMessage

from app import calcom_api, storage
from app.pipeline import runner
from tests.conftest import _open_job
from tests.test_chat_actions import _call, _card, _confirm, _count, _rows_of, _stub_checklist
from tests.test_chat_api import _session, sse
from tests.test_portal_mcp import TOKEN, _set, mcp_cv  # noqa: F401 - mcp_cv is a fixture

ARGS = {"title": "Finance Manager", "kualifikasi": "Menguasai Excel\nS1 Akuntansi", "persona": "Menyusun laporan keuangan",
        "portal_position": "finance manager"}


def _quiet(monkeypatch) -> list[str]:
    async def fake_upload(path, data, mime):
        return None

    async def no_calcom(job_id):
        return None
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    monkeypatch.setattr(calcom_api, "ensure_interview_link", no_calcom)
    started: list[str] = []
    monkeypatch.setattr(runner, "start_screening", started.append)
    return started


async def test_one_card_creates_opens_and_fills_the_job(client, as_user, hr_user, scripted_chat, mcp_cv, monkeypatch):
    _stub_checklist(monkeypatch)
    started = _quiet(monkeypatch)
    as_user(hr_user)
    await _set(client, url=mcp_cv, token=TOKEN)
    _, _, card = await _card(client, scripted_chat, _call("recruit_for_position", {**ARGS, "salary_max": 9_000_000}))
    assert card["kind"] == "auto_recruit"
    assert card["summary"].startswith('Buka lowongan "Finance Manager" dan tarik 20 CV "Finance Manager" dari portal?')
    assert card["items"][0]["label"] == "Gaji: - – Rp9.000.000 · Lokasi: - · Jadwal: -"
    assert {"id": "m1", "label": "Wajib: Menguasai Excel"} in card["items"]
    assert await _count("jobs") == 0  # a card only
    body = (await _confirm(client, card["id"])).json()
    [job] = await _rows_of("select id::text as id, status, auto_advance, auto_level, salary_max, checklist, seniority from jobs")
    assert job["seniority"] == "mid"  # the AI suggested none: "mid" keeps the score gate on (6 Dec 2026)
    assert body["status"] == "done" and body["result"]["link"] == f"/jobs/{job['id']}"
    assert (job["status"], job["auto_advance"], job["auto_level"], job["salary_max"]) == ("open", True, "longgar", 9_000_000)
    assert [i["text"] for i in job["checklist"]["items"]] == ["Menguasai Excel"]  # the checklist HR saw, not a new one
    rows = await _rows_of("select source, external_id from applications")
    assert len(rows) == 20 == len(started) and {r["source"] for r in rows} == {"portal"}
    assert all(r["external_id"].startswith(f"mcp-cv:{job['id']}:") for r in rows)
    await _confirm(client, card["id"])  # a second press runs nothing again
    assert await _count("jobs") == 1 and await _count("applications") == 20


async def test_no_card_when_the_job_exists_or_the_portal_has_no_such_position(client, as_user, hr_user, scripted_chat, mcp_cv, monkeypatch):
    _stub_checklist(monkeypatch)
    await _open_job()  # "Finance Manager" is open already
    as_user(hr_user)
    await _set(client, url=mcp_cv, token=TOKEN)
    calls = [
        _call("recruit_for_position", ARGS, "c1"),
        _call("recruit_for_position", {**ARGS, "title": "Astronot", "portal_position": "Astronaut"}, "c2"),
        _call("recruit_for_position", {**ARGS, "title": "Kasir", "salary_min": 9, "salary_max": 1}, "c3"),
    ]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="ok"))
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "cari 1 kandidat"})
    answers = [json.loads(m.content)["error"] for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert "import_from_portal" in answers[0] and "portal_catalog" in answers[1] and "salary_min" in answers[2]
    assert await _count("pending_actions") == 0 and await _count("jobs") == 1
