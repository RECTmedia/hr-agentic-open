import pytest

from app import db, storage
from app.config import settings
from app.pipeline import runner
from tests.conftest import _open_job, _screen, wait_for_stage

PDF = b"%PDF-1.4 portal cv"


@pytest.fixture
def portal(monkeypatch, pipeline):
    stored = {}

    async def fake_upload(path, data, mime):
        stored[path] = data
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    monkeypatch.setattr(settings, "intake_secret", "portal-secret")
    return stored


def _form(job_id: str, external_id="P-1", **extra):
    data = {"job_id": job_id, "external_id": external_id, "name": "Budi Santoso", "email": "budi@example.org",
            "phone": "0812 3456 7890", "consent": "true", **extra}
    return {"data": {k: v for k, v in data.items() if v is not None}, "files": {"cv": ("budi.pdf", PDF, "application/pdf")}}


async def _post(client, job_id, secret="portal-secret", **kw):
    return await client.post("/intake/applications", headers={"X-Intake-Secret": secret}, **_form(job_id, **kw))


async def test_a_portal_application_is_screened_without_hr_and_prefers_the_portal_contact(client, portal):
    job_id = await _open_job()
    r = await _post(client, job_id)
    assert r.status_code == 201 and r.json()["status"] == "received"
    app_id = r.json()["application_id"]
    assert await wait_for_stage(app_id, "needs_review", 5)  # the real background screening (fake AI)
    a = await db.get_application(app_id)
    assert a["source"] == "portal" and a["consent_at"] is not None
    # the fake CV says Ani / a@example.com; what the candidate typed on the portal form wins
    assert a["email"] == "budi@example.org" and a["candidate_name"] == "Budi Santoso" and a["phone_e164"] == "+6281234567890"


async def test_a_resend_creates_nothing_new(client, portal):
    job_id = await _open_job()
    first = (await _post(client, job_id)).json()["application_id"]
    again = await _post(client, job_id)
    assert again.status_code == 200 and again.json() == {"application_id": first, "status": "duplicate"}
    async with db.pool.connection() as conn:
        n = (await (await conn.execute("select count(*) as n from applications where source = 'portal'")).fetchone())["n"]
    assert n == 1


async def test_the_job_can_be_named_by_the_portal_ref(client, portal):
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set external_ref = 'CS-BKS-01' where id = %s", (job_id,))
    r = await _post(client, "", external_job_ref="CS-BKS-01")
    assert r.status_code == 201


@pytest.mark.parametrize("change, status", [
    ({"consent": "false"}, 422), ({"external_id": ""}, 422), ({"job": "not-a-job"}, 404),
])
async def test_refusals(client, portal, change, status):
    job_id = change.pop("job", None) or await _open_job()
    assert (await _post(client, job_id, **change)).status_code == status


async def test_a_closed_job_and_a_bad_secret(client, portal):
    job_id = await _open_job()
    assert (await _post(client, job_id, secret="nope")).status_code == 401
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    assert (await _post(client, job_id)).status_code == 409


async def test_not_a_cv_is_refused(client, portal):
    job_id = await _open_job()
    form = _form(job_id)
    form["files"] = {"cv": ("x.txt", b"hello", "text/plain")}
    r = await client.post("/intake/applications", headers={"X-Intake-Secret": "portal-secret"}, **form)
    assert r.status_code == 415


async def test_the_portal_name_is_what_everyone_sees_and_bad_portal_contacts_keep_the_cv_ones(client, portal):
    job_id = await _open_job()
    r = await _post(client, job_id, email="budi@gmail", phone="-")
    app_id = r.json()["application_id"]
    assert await wait_for_stage(app_id, "needs_review", 5)
    a = await db.get_application(app_id)
    assert a["screen"]["contact"]["name"] == "Budi Santoso"  # the card, chat and emails read this
    assert a["email"] == "a@example.com"  # the portal's broken address didn't replace the CV's


async def test_a_retry_after_the_job_closed_still_says_duplicate(client, portal):
    job_id = await _open_job()
    first = (await _post(client, job_id)).json()["application_id"]
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    again = await _post(client, job_id)
    assert again.status_code == 200 and again.json() == {"application_id": first, "status": "duplicate"}


async def test_an_over_long_id_is_refused_not_cut(client, portal):
    assert (await _post(client, await _open_job(), external_id="x" * 201)).status_code == 422


async def test_a_non_ascii_secret_is_a_401(client, portal):
    r = await client.post("/intake/applications", headers={"X-Intake-Secret": "s\u00e9cret".encode("latin-1")}, **_form(await _open_job()))
    assert r.status_code == 401
