import uuid

import openai
import psycopg
import pytest

from app import db
from app.ai import checklist as checklist_mod
from app.ai.schemas import Checklist, ChecklistItem
from app.config import settings
from tests.conftest import _open_job

BODY = {"title": "Staff Akuntansi", "kualifikasi": "Usia maksimal 35 tahun. Menguasai Excel.", "persona": "Pernah di FMCG"}


def _fixed() -> Checklist:
    return Checklist(
        items=[
            ChecklistItem(id="m1", kind="must", text="Usia maksimal 35 tahun"),
            ChecklistItem(id="m2", kind="must", text="Menguasai Excel"),
        ],
        excluded=[],
    )


@pytest.fixture
def stub_ai(monkeypatch):
    async def fake(kualifikasi, persona):
        return _fixed()
    monkeypatch.setattr(checklist_mod, "generate_checklist", fake)


def _rows(sql):
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        return conn.execute(sql).fetchall()


async def _create(client, hr_user, as_user):
    as_user(hr_user)
    r = await client.post("/jobs", json=BODY)
    assert r.status_code == 201
    return r.json()


async def test_create_job_excludes_age(client, hr_user, as_user, stub_ai):
    body = await _create(client, hr_user, as_user)
    assert body["status"] == "draft"
    assert not any("Usia" in i["text"] for i in body["checklist"]["items"])
    assert len(body["checklist"]["excluded"]) == 1
    (run,) = _rows("select step, ok, job_id::text, model from ai_runs")
    assert run[:2] == ("checklist", True) and run[2] == body["id"] and run[3] == settings.llm_model


async def test_create_job_502_when_generation_fails(client, hr_user, as_user, monkeypatch):
    async def boom(kualifikasi, persona):
        raise checklist_mod.ChecklistError("bad json")
    monkeypatch.setattr(checklist_mod, "generate_checklist", boom)
    as_user(hr_user)
    r = await client.post("/jobs", json=BODY)
    assert r.status_code == 502
    assert r.json() == {"detail": "Checklist gagal dibuat. Coba lagi."}
    assert _rows("select 1 from jobs") == []
    assert _rows("select ok, job_id, error from ai_runs") == [(False, None, "bad json")]


async def test_create_job_502_when_llm_client_cannot_be_built(client, hr_user, as_user, monkeypatch):
    def no_key(schema):
        raise openai.OpenAIError("Missing credentials")
    monkeypatch.setattr(checklist_mod, "structured", no_key)
    as_user(hr_user)
    r = await client.post("/jobs", json=BODY)
    assert r.status_code == 502
    assert r.json() == {"detail": "Checklist gagal dibuat. Coba lagi."}
    assert _rows("select 1 from jobs") == []
    assert [row[0] for row in _rows("select ok from ai_runs")] == [False]


async def test_put_checklist_rejects_unfair_item(client, hr_user, as_user, stub_ai):
    job = await _create(client, hr_user, as_user)
    bad = _fixed().model_dump()
    r = await client.put(f"/jobs/{job['id']}/checklist", json={"checklist": bad})
    assert r.status_code == 422
    assert "Usia maksimal 35 tahun" in r.json()["detail"]["unfair"]


async def test_put_checklist_saves_when_fair(client, hr_user, as_user, stub_ai):
    job = await _create(client, hr_user, as_user)
    ok = {"items": [{"id": "m1", "kind": "must", "text": "Menguasai Excel"}], "excluded": []}
    assert (await client.put(f"/jobs/{job['id']}/checklist", json={"checklist": ok})).status_code == 200
    (saved,) = _rows("select checklist from jobs")
    assert saved[0]["items"][0]["text"] == "Menguasai Excel"


async def test_lock_then_edit_is_conflict(client, hr_user, as_user, stub_ai):
    job = await _create(client, hr_user, as_user)
    assert (await client.post(f"/jobs/{job['id']}/lock")).status_code == 200
    assert _rows("select status, locked_at is not null from jobs") == [("open", True)]
    assert (await client.post(f"/jobs/{job['id']}/lock")).status_code == 409
    ok = {"items": [], "excluded": []}
    assert (await client.put(f"/jobs/{job['id']}/checklist", json={"checklist": ok})).status_code == 409


async def test_jobs_routes_are_hr_only(client, ceo_user, as_user):
    as_user(ceo_user)
    assert (await client.post("/jobs", json=BODY)).status_code == 403
    empty = {"checklist": {"items": [], "excluded": []}}
    assert (await client.put("/jobs/00000000-0000-0000-0000-000000000000/checklist", json=empty)).status_code == 403
    assert (await client.post("/jobs/00000000-0000-0000-0000-000000000000/lock")).status_code == 403


async def test_unknown_job_is_404(client, hr_user, as_user):
    as_user(hr_user)
    r = await client.post("/jobs/00000000-0000-0000-0000-000000000000/lock")
    assert r.status_code == 404


async def test_set_interview_link_requires_https(client, hr_user, as_user):
    job_id = await _open_job()
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/interview-link", json={"url": "http://cal.com/ceo"})
    assert r.status_code == 422
    r = await client.put(f"/jobs/{job_id}/interview-link", json={"url": "https://cal.com/hr"})
    assert r.status_code == 200
    assert r.json() == {"id": job_id, "interview_link": "https://cal.com/hr"}
    assert _rows("select interview_link from jobs")[0][0] == "https://cal.com/hr"


async def test_set_interview_link_is_hr_only(client, ceo_user, as_user):
    job_id = await _open_job()
    as_user(ceo_user)
    r = await client.put(f"/jobs/{job_id}/interview-link", json={"url": "https://cal.com/ceo"})
    assert r.status_code == 403


async def test_set_interview_link_unknown_job_404(client, hr_user, as_user):
    as_user(hr_user)
    r = await client.put(f"/jobs/{uuid.uuid4()}/interview-link", json={"url": "https://cal.com/ceo"})
    assert r.status_code == 404


async def test_staff_emails_lists_users_with_profiles(db_pool, hr_user, ceo_user):
    emails = await db.staff_emails()
    assert emails and all("@" in e for e in emails)


async def test_get_application_returns_name_and_interview_link(db_pool):
    job_id = await _open_job()
    await db.set_interview_link(job_id, "https://cal.com/ceo")
    app_id = await db.create_application(job_id, f"{job_id}/cv.pdf", "cv.pdf", "application/pdf")
    row = await db.get_application(app_id)
    assert row["interview_link"] == "https://cal.com/ceo" and str(row["job_id"]) == job_id
    assert "candidate_name" in row


async def test_set_interview_link_rejects_closed_job(client, hr_user, as_user):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/interview-link", json={"url": "https://cal.com/ceo"})
    assert r.status_code == 409


DETAILS = {"salary_min": 4_500_000, "salary_max": 5_500_000, "show_salary": False, "location": "Bekasi", "work_schedule": "Senin-Sabtu"}


async def test_create_job_saves_pay_place_and_hours(client, hr_user, as_user, stub_ai):
    as_user(hr_user)
    r = await client.post("/jobs", json={**BODY, **DETAILS, "location": "  Bekasi  "})
    job = await db.get_job(r.json()["id"])
    assert {k: job[k] for k in DETAILS} == DETAILS


async def test_job_details_change_after_the_checklist_is_locked(client, hr_user, as_user):
    job_id = await _open_job()  # locked
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/details", json={**DETAILS, "show_salary": True, "work_schedule": " "})
    assert r.status_code == 200
    job = await db.get_job(job_id)
    assert job["show_salary"] is True and job["work_schedule"] is None and job["salary_max"] == 5_500_000


@pytest.mark.parametrize("bad", [{"salary_min": 6_000_000, "salary_max": 5_000_000}, {"salary_min": -1}, {"location": "x" * 201}])
async def test_job_details_refuse_bad_values(client, hr_user, as_user, bad):
    job_id = await _open_job()
    as_user(hr_user)
    assert (await client.put(f"/jobs/{job_id}/details", json=bad)).status_code == 422


async def test_job_details_unknown_job_and_ceo(client, hr_user, ceo_user, as_user):
    as_user(hr_user)
    assert (await client.put(f"/jobs/{uuid.uuid4()}/details", json=DETAILS)).status_code == 404
    as_user(ceo_user)
    assert (await client.put(f"/jobs/{await _open_job()}/details", json=DETAILS)).status_code == 403


async def test_close_only_when_nobody_is_in_progress(client, hr_user, ceo_user, as_user, pipeline):
    from app.pipeline import runner
    from tests.conftest import _open_job
    job_id = await _open_job()
    a = await db.create_application(job_id, f"{job_id}/a.pdf", "a.pdf", "application/pdf")
    await runner.run_screening(a)
    as_user(ceo_user)
    assert (await client.post(f"/jobs/{job_id}/close")).status_code == 403
    as_user(hr_user)
    r = await client.post(f"/jobs/{job_id}/close")
    assert r.status_code == 409 and "1 kandidat" in r.json()["detail"]
    await runner.resume(a, "reject", hr_user.id)
    await runner.resume(a, "notify", hr_user.id)  # the notice is out: nothing left to do
    assert (await client.post(f"/jobs/{job_id}/close")).json() == {"id": job_id, "status": "closed"}
    assert (await client.post(f"/jobs/{job_id}/close")).status_code == 409  # already closed
