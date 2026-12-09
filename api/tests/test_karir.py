"""Candidates apply directly on the public careers page."""
import pytest

from app import db, main, storage
from app.config import settings
from tests.conftest import _open_job, wait_for_stage

PDF = b"%PDF-1.4 karir cv"


@pytest.fixture
def karir(monkeypatch, pipeline):
    stored = {}

    async def fake_upload(path, data, mime):
        stored[path] = data
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    monkeypatch.setattr(main, "_recent_public", [])
    monkeypatch.setattr(main, "_inflight_public", 0)
    return stored


def _form(**extra):
    data = {"name": "Sari Dewi", "email": "sari@example.org", "phone": "0812 3456 7890", "consent": "true", **extra}
    return {"data": {k: v for k, v in data.items() if v is not None}, "files": {"cv": ("sari.pdf", PDF, "application/pdf")}}


async def _apply(client, job_id, **kw):
    return await client.post(f"/public/jobs/{job_id}/apply", **_form(**kw))


async def test_the_list_shows_open_jobs_without_the_persona_or_checklist(client, karir):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set salary_min = 8000000, salary_max = 10000000, show_salary = false, "
                           "location = 'Bekasi' where id = %s", (job_id,))
        draft = await (await conn.execute("insert into jobs (title, kualifikasi, persona) values ('Draf', 'x', 'y') returning id")).fetchone()
    body = (await client.get("/public/jobs")).json()
    assert [j["id"] for j in body["jobs"]] == [job_id] and str(draft["id"]) not in str(body)
    job = body["jobs"][0]
    assert set(job) == {"id", "title", "kualifikasi", "location", "work_schedule", "salary"}
    assert job["salary"] is None and job["location"] == "Bekasi"  # the range stays hidden unless HR shows it
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set show_salary = true where id = %s", (job_id,))
    assert (await client.get(f"/public/jobs/{job_id}")).json()["job"]["salary"] == {"min": 8000000, "max": 10000000}


async def test_a_closed_or_unknown_job_is_404(client, karir):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    assert (await client.get(f"/public/jobs/{job_id}")).status_code == 404
    assert (await _apply(client, job_id)).status_code == 404


async def test_a_candidate_applies_and_is_screened_with_what_they_typed(client, karir):
    job_id = await _open_job()
    r = await _apply(client, job_id)
    assert r.status_code == 201 and r.json() == {"status": "received"}
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select id::text as id from applications where source = 'karir'")).fetchone()
    assert await wait_for_stage(row["id"], "needs_review", 5)
    a = await db.get_application(row["id"])
    assert a["consent_at"] is not None and a["candidate_name"] == "Sari Dewi" and a["phone_e164"] == "+6281234567890"
    again = await _apply(client, job_id, email="SARI@example.org")  # same person, same job
    assert again.status_code == 200 and again.json() == {"status": "duplicate"}


async def test_every_field_is_checked_and_named(client, karir):
    job_id = await _open_job()
    r = await _apply(client, job_id, name="", email="nope", phone="12", consent=None)
    assert r.status_code == 422 and set(r.json()["errors"]) == {"name", "email", "phone", "consent"}
    r = await client.post(f"/public/jobs/{job_id}/apply", data=_form()["data"])  # no CV
    assert r.status_code == 422
    r = await client.post(f"/public/jobs/{job_id}/apply", data=_form()["data"], files={"cv": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 415


async def test_a_bot_filling_the_trap_is_told_ok_but_nothing_is_stored(client, karir):
    job_id = await _open_job()
    r = await _apply(client, job_id, ref_code="spam")
    assert r.status_code == 201 and karir == {}
    assert await db.applications_since("karir", "2000-01-01") == 0


async def test_the_daily_and_per_minute_caps(client, karir, monkeypatch):
    job_id = await _open_job()
    monkeypatch.setattr(settings, "public_apply_daily_limit", 1)
    assert (await _apply(client, job_id)).status_code == 201
    r = await _apply(client, job_id, email="lain@example.org")
    assert r.status_code == 429 and "besok" in r.json()["detail"]
    monkeypatch.setattr(settings, "public_apply_daily_limit", 100)
    monkeypatch.setattr(settings, "public_apply_per_minute", 2)
    assert (await _apply(client, job_id, email="dua@example.org")).status_code == 201
    assert (await _apply(client, job_id, email="tiga@example.org")).status_code == 429


async def test_rejected_requests_give_their_slot_back(client, karir, monkeypatch):
    job_id = await _open_job()
    monkeypatch.setattr(settings, "public_apply_per_minute", 1)
    for i in range(3):  # junk files cost nothing and must not lock out the room
        r = await client.post(f"/public/jobs/{job_id}/apply", data=_form(email=f"j{i}@example.org")["data"],
                              files={"cv": ("x.txt", b"hello", "text/plain")})
        assert r.status_code == 415
    assert (await _apply(client, job_id)).status_code == 201
    assert main._inflight_public == 0


async def test_an_oversized_body_is_refused_before_it_is_read(client, karir):
    job_id = await _open_job()
    r = await client.post(f"/public/jobs/{job_id}/apply", content=b"x",
                          headers={"Content-Type": "multipart/form-data; boundary=b", "Content-Length": str(50 * 1024 * 1024)})
    assert r.status_code == 413
