from uuid import uuid4

import pytest

from app import db, storage
from app.ai import screening
from app.ai.schemas import Checklist, ChecklistItem
from app.ai.screening import ScreenOutcome
from app.main import detect_cv_mime
from app.pipeline import runner
from tests.conftest import UNREADABLE, _open_job, _screen, stage_path, wait_for_stage

PDF = b"%PDF-1.4 test"
PNG = b"\x89PNG\r\n\x1a\n test"


def _file(name: str, data: bytes, mime: str = "application/pdf", field: str = "files"):
    return (field, (name, data, mime))


@pytest.fixture
def uploads(monkeypatch):
    stored = {}

    async def fake_upload(path, data, mime):
        stored[path] = (data, mime)
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    return stored


async def _count_applications() -> int:
    return len(await db.application_ids())


async def _screened(job_id: str, name: str = "cv.pdf") -> str:
    """An application that has been screened for real and now waits at needs_review."""
    app_id = await db.create_application(job_id, f"{job_id}/{name}", name, "application/pdf")
    await runner.run_screening(app_id)
    return app_id


def test_detect_cv_mime():
    assert detect_cv_mime(PDF) == "application/pdf"
    assert detect_cv_mime(PNG) == "image/png"
    assert detect_cv_mime(b"\xff\xd8\xff\xe0 jpeg") == "image/jpeg"
    assert detect_cv_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert detect_cv_mime(b"RIFF\x00\x00\x00\x00WAVEfmt ") is None
    assert detect_cv_mime(b"PK\x03\x04") is None


async def test_upload_rejects_docx_renamed_pdf(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    job_id = await _open_job()
    r = await client.post(f"/jobs/{job_id}/cvs", files=[_file("cv.pdf", b"PK\x03\x04 docx")])
    assert r.status_code == 200
    assert r.json() == {"accepted": [], "rejected": [{"filename": "cv.pdf", "reason": "Bukan PDF atau gambar"}]}
    assert await _count_applications() == 0
    assert uploads == {}


async def test_upload_rejects_over_10_mb(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    job_id = await _open_job()
    big = PDF + b"0" * (10 * 1024 * 1024)
    r = await client.post(f"/jobs/{job_id}/cvs", files=[_file("big.pdf", big)])
    assert r.json()["rejected"] == [{"filename": "big.pdf", "reason": "Lebih dari 10 MB"}]
    assert await _count_applications() == 0


async def test_upload_to_draft_job_is_conflict(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    checklist = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[])
    job = await db.create_job("Draft", "k", "p", checklist, None)
    r = await client.post(f"/jobs/{job['id']}/cvs", files=[_file("cv.pdf", PDF)])
    assert r.status_code == 409


async def test_upload_over_200_files_is_413(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    job_id = await _open_job()
    r = await client.post(f"/jobs/{job_id}/cvs", files=[_file(f"{i}.pdf", PDF) for i in range(201)])
    assert r.status_code == 413
    assert await _count_applications() == 0


@pytest.mark.parametrize("path", ["/jobs/{id}/cvs", "/applications/{id}/cv"])
async def test_upload_body_is_not_read_before_sign_in(client, path):
    # A malformed body gets 401, not a parse error: sign-in is checked before any upload is read,
    # so nobody can make the server spool files without signing in.
    r = await client.post(
        path.format(id=uuid4()),
        content=b"not really multipart",
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    assert r.status_code == 401


async def test_upload_with_no_files_is_422(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    job_id = await _open_job()
    r = await client.post(f"/jobs/{job_id}/cvs", data={"other": "x"})
    assert r.status_code == 422


async def test_upload_is_hr_only(client, ceo_user, as_user, pipeline, uploads):
    as_user(ceo_user)
    job_id = await _open_job()
    r = await client.post(f"/jobs/{job_id}/cvs", files=[_file("cv.pdf", PDF)])
    assert r.status_code == 403


async def test_upload_accepts_pdf_and_png(client, hr_user, as_user, pipeline, uploads):
    as_user(hr_user)
    job_id = await _open_job()
    r = await client.post(
        f"/jobs/{job_id}/cvs", files=[_file("a.pdf", PDF), _file("b.png", PNG, "image/png")]
    )
    assert r.status_code == 200
    body = r.json()
    assert body["rejected"] == []
    assert [a["filename"] for a in body["accepted"]] == ["a.pdf", "b.png"]
    assert {m for _, m in uploads.values()} == {"application/pdf", "image/png"}
    for a in body["accepted"]:
        assert (await stage_path(a["application_id"]))[:2] == [None, "screening"]
        assert await wait_for_stage(a["application_id"], "needs_review", 5)  # start_screening ran for real


async def test_shortlist_without_email_is_conflict(client, hr_user, as_user, screen_sequence):
    screen_sequence(_screen(None))
    as_user(hr_user)
    app_id = await _screened(await _open_job())
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "shortlist"})
    assert r.status_code == 409 and r.json() == {"detail": "Tambahkan email dulu"}
    r = await client.post(f"/applications/{app_id}/email", json={"email": "ani@example.com"})
    assert r.status_code == 200
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "shortlist"})
    assert r.status_code == 200
    assert (await db.get_application(app_id))["stage"] == "confirming"


async def test_invalid_email_counts_as_missing(client, hr_user, as_user, screen_sequence):
    screen_sequence(_screen("not-an-email"))
    as_user(hr_user)
    app_id = await _screened(await _open_job())
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "shortlist"})
    assert r.status_code == 409 and r.json() == {"detail": "Tambahkan email dulu"}
    r = await client.post(f"/applications/{app_id}/email", json={"email": "not-an-email"})
    assert r.status_code == 422


async def test_email_creates_candidate_when_missing(client, hr_user, as_user, outcome_unreadable):
    as_user(hr_user)
    app_id = await _screened(await _open_job())
    assert (await db.get_application(app_id))["candidate_id"] is None
    r = await client.post(f"/applications/{app_id}/email", json={"email": "ani@example.com"})
    assert r.status_code == 200
    assert (await db.get_application(app_id))["email"] == "ani@example.com"


async def test_email_taken_by_another_candidate_links_to_it(client, hr_user, as_user, screen_sequence):
    screen_sequence(_screen("a@example.com"), _screen(None))
    as_user(hr_user)
    job_id = await _open_job()
    first = await _screened(job_id, "1.pdf")
    second = await _screened(job_id, "2.pdf")
    placeholder = (await db.get_application(second))["candidate_id"]
    r = await client.post(f"/applications/{second}/email", json={"email": "A@example.com"})
    assert r.status_code == 200
    first_row, second_row = await db.get_application(first), await db.get_application(second)
    assert second_row["candidate_id"] == first_row["candidate_id"] != placeholder
    async with db.pool.connection() as conn:
        cur = await conn.execute("select count(*) as n from candidates where id = %s", (placeholder,))
        assert (await cur.fetchone())["n"] == 0
    r = await client.post(f"/applications/{second}/actions", json={"action": "shortlist"})
    assert r.status_code == 200


async def test_action_not_allowed_is_409(client, hr_user, as_user, app_id):
    as_user(hr_user)
    await runner.run_screening(app_id)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "undo"})
    assert r.status_code == 409 and r.json() == {"detail": "Status kandidat sudah berubah. Muat ulang halaman."}
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "nope"})
    assert r.status_code == 422


@pytest.mark.parametrize("action", ["reject", "rescreen", "offer", "rebrief"])
async def test_actions_are_hr_only(client, ceo_user, as_user, app_id, action):
    as_user(ceo_user)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": action})
    assert r.status_code == 403


@pytest.mark.parametrize("error", [UNREADABLE, ScreenOutcome(None, "failed_checks", "no result for item m1")])
async def test_rescreen_retries_an_errored_screen(client, hr_user, as_user, screen_sequence, error):
    screen_sequence(error, _screen())
    as_user(hr_user)
    app_id = await _screened(await _open_job())
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "rescreen"})
    assert r.status_code == 200
    a = await db.get_application(app_id)
    assert (a["stage"], a["ai_error"], a["skills_score"]) == ("needs_review", None, 80)


async def test_rescreen_without_an_ai_error_is_409(client, hr_user, as_user, app_id):
    as_user(hr_user)
    await runner.run_screening(app_id)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "rescreen"})
    assert r.status_code == 409 and r.json() == {"detail": "Status kandidat sudah berubah. Muat ulang halaman."}


async def test_reject_then_undo(client, hr_user, as_user, app_id):
    as_user(hr_user)
    await runner.run_screening(app_id)
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "reject"})).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "undo"})).status_code == 200
    assert (await db.get_application(app_id))["stage"] == "needs_review"


async def _rejected(client, job_id: str, name: str) -> str:
    app_id = await _screened(job_id, name)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "reject"})
    assert r.status_code == 200
    return app_id


async def test_notify_closes_a_candidate_without_email_and_never_resends(client, hr_user, as_user, screen_sequence, sent_emails):
    screen_sequence(_screen("a@example.com"), _screen(None))
    as_user(hr_user)
    job_id = await _open_job()
    with_email = await _rejected(client, job_id, "1.pdf")
    without = await _rejected(client, job_id, "2.pdf")
    r = await client.post(f"/jobs/{job_id}/notify-rejections")
    assert r.status_code == 200
    assert r.json() == {"sent": 1, "unreachable": [without], "failed": []}
    assert (await db.get_application(with_email))["stage"] == "rejected"
    closed = await db.get_application(without)
    assert closed["stage"] == "rejected" and closed["contact_state"] == "unreachable" and closed["rejection_sent_at"] is None
    assert await db.applications_in_stage("rejected_pending", job_id) == []  # "to notify" is empty
    r = await client.post(f"/jobs/{job_id}/notify-rejections")
    assert r.json()["sent"] == 0
    assert sent_emails == [("a@example.com", "Finance Manager")]


async def test_notify_continues_after_a_failed_send(
    client, hr_user, as_user, email_fails_once, screen_sequence, sent_emails
):
    screen_sequence(_screen("a@example.com"), _screen("b@example.com"))
    as_user(hr_user)
    job_id = await _open_job()
    first = await _rejected(client, job_id, "1.pdf")
    second = await _rejected(client, job_id, "2.pdf")
    r = await client.post(f"/jobs/{job_id}/notify-rejections")
    assert r.json() == {"sent": 1, "unreachable": [], "failed": [first]}
    assert (await db.get_application(second))["stage"] == "rejected"
    r = await client.post(f"/jobs/{job_id}/notify-rejections")  # the failed one is retried
    assert r.json()["sent"] == 1 and r.json()["failed"] == []
    assert len(sent_emails) == 2


async def test_notify_is_hr_only(client, ceo_user, as_user, pipeline):
    as_user(ceo_user)
    r = await client.post(f"/jobs/{await _open_job()}/notify-rejections")
    assert r.status_code == 403


async def test_replace_cv_requires_rescreen(client, hr_user, as_user, app_id, uploads):
    as_user(hr_user)
    await runner.run_screening(app_id)  # valid outcome, so no rescreen offered
    r = await client.post(f"/applications/{app_id}/cv", files=[_file("new.pdf", PDF, field="file")])
    assert r.status_code == 409
    assert uploads == {}


async def test_replace_cv_rescreens(client, hr_user, as_user, app_id, outcome_unreadable, uploads, monkeypatch):
    as_user(hr_user)
    await runner.run_screening(app_id)
    assert "rescreen" in await runner.allowed_actions(app_id)
    old = await db.get_application(app_id)

    async def fine(data, mime, checklist):
        return _screen()
    monkeypatch.setattr(screening, "screen_cv", fine)
    r = await client.post(f"/applications/{app_id}/cv", files=[_file("new.png", PNG, "image/png", "file")])
    assert r.status_code == 200
    assert uploads == {old["cv_path"]: (PNG, "image/png")}
    new = await db.get_application(app_id)
    assert (new["cv_filename"], new["cv_mime"], new["ai_error"]) == ("new.png", "image/png", None)
    assert new["stage"] == "needs_review"


async def test_replace_cv_rejects_non_cv(client, hr_user, as_user, app_id, outcome_unreadable, uploads):
    as_user(hr_user)
    await runner.run_screening(app_id)
    r = await client.post(f"/applications/{app_id}/cv", files=[_file("x.pdf", b"PK\x03\x04", field="file")])
    assert r.status_code == 415
    assert uploads == {}


async def test_cv_url_for_any_staff(client, ceo_user, as_user, app_id, monkeypatch):
    async def fake_sign(path, seconds=300):
        return f"https://signed.test/{path}"
    monkeypatch.setattr(storage, "signed_cv_url", fake_sign)
    as_user(ceo_user)
    r = await client.get(f"/applications/{app_id}/cv-url")
    assert r.status_code == 200
    assert r.json() == {"url": f"https://signed.test/{(await db.get_application(app_id))['cv_path']}"}
    r = await client.get("/applications/00000000-0000-0000-0000-000000000000/cv-url")
    assert r.status_code == 404


async def test_phone_makes_a_candidate_reachable_on_whatsapp(client, hr_user, as_user, outcome_unreadable, monkeypatch, ceo_user):
    from app.config import settings
    monkeypatch.setattr(settings, "openwa_url", "https://openwa.test/api")
    monkeypatch.setattr(settings, "openwa_api_key", "k")
    monkeypatch.setattr(settings, "openwa_session", "0d333003-eb12-4f48-a194-c5268184e4ee")
    as_user(hr_user)
    app_id = await _screened(await _open_job())
    assert (await client.post(f"/applications/{app_id}/phone", json={"phone": "12"})).status_code == 422
    r = await client.post(f"/applications/{app_id}/phone", json={"phone": "0812-3456-7890"})
    assert r.status_code == 200 and r.json()["phone"] == "+6281234567890"
    a = await db.get_application(app_id)
    assert a["phone_e164"] == "+6281234567890"
    from app import notify
    assert notify.reachable(a)  # no email, but WhatsApp now reaches them
    as_user(ceo_user)
    assert (await client.post(f"/applications/{app_id}/phone", json={"phone": "0812-3456-7890"})).status_code == 403


async def test_phone_taken_by_another_candidate_links_to_it(client, hr_user, as_user, screen_sequence):
    from tests.test_whatsapp import _with_phone
    screen_sequence(_with_phone("a@example.com"), _screen(None))
    as_user(hr_user)
    job_id = await _open_job()
    first = await _screened(job_id, "1.pdf")
    second = await _screened(job_id, "2.pdf")
    await client.post(f"/applications/{second}/phone", json={"phone": "+62 812 3456 7890"})
    assert (await db.get_application(second))["candidate_id"] == (await db.get_application(first))["candidate_id"]
