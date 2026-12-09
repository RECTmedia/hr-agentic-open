import io
from urllib.parse import quote

import openpyxl
import pytest

from app import db
from app.config import settings
from app.reports import pick
from tests.conftest import _open_job
from tests.test_report_data import _apply, _screened_job

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NOT_ENOUGH = {"detail": "Finalis belum cukup: sahkan minimal 2 kandidat Siap wawancara dulu."}


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(pick, "_cache", {})


class Raises:
    async def ainvoke(self, messages):
        raise RuntimeError("model down")


async def _two_finalists(title: str | None = None) -> str:
    job_id = await _open_job()
    if title:
        async with db.pool.connection() as conn:
            await conn.execute("update jobs set title = %s where id = %s", (title, job_id))
    for name, score in (("Ani", 80), ("Budi", 60)):
        await _apply(job_id, name, "shortlisted", skills_score=score)
    return job_id


def _cells(data: bytes) -> list:
    wb = openpyxl.load_workbook(io.BytesIO(data))
    return [c for ws in wb for r in ws.iter_rows(values_only=True) for c in r]


async def test_attention_downloads_as_xlsx_and_pdf(client, as_user, hr_user):
    as_user(hr_user)
    await _open_job()
    x = await client.get("/reports/attention.xlsx")
    assert x.status_code == 200 and x.headers["content-type"] == XLSX and x.headers["cache-control"] == "no-store"
    assert "Finance Manager" in _cells(x.content)
    p = await client.get("/reports/attention.pdf")
    assert p.status_code == 200 and p.headers["content-type"] == "application/pdf" and p.content[:5] == b"%PDF-"


async def test_ceo_can_download_reports(client, as_user, ceo_user, monkeypatch):
    as_user(ceo_user)
    monkeypatch.setattr(pick, "_picker", lambda: Raises())
    assert (await client.get("/reports/attention.xlsx")).status_code == 200
    job_id = await _two_finalists()
    assert (await client.get(f"/reports/finalists.xlsx?job_id={job_id}")).status_code == 200


async def test_finalists_needs_two(client, as_user, hr_user):
    as_user(hr_user)
    job_id = await _open_job()
    await _apply(job_id, "Solo", "shortlisted")
    r = await client.get(f"/reports/finalists.pdf?job_id={job_id}")
    assert r.status_code == 409 and r.json() == NOT_ENOUGH


async def test_report_without_pick_when_ai_fails(client, as_user, hr_user, monkeypatch):
    as_user(hr_user)
    monkeypatch.setattr(pick, "_picker", lambda: Raises())
    job_id = await _two_finalists()
    r = await client.get(f"/reports/finalists.xlsx?job_id={job_id}")
    assert r.status_code == 200 and "Tidak ada saran AI kali ini." in _cells(r.content)
    r = await client.get(f"/reports/finalists.pdf?job_id={job_id}")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


async def test_finalists_report_includes_the_pick(client, as_user, hr_user, monkeypatch):
    as_user(hr_user)

    async def fake(report):
        return pick.PickOutcome({"application_id": "x", "name": "Ani", "reasons": [], "risks": []}, None)

    monkeypatch.setattr(pick, "make_pick", fake)
    job_id = await _two_finalists()
    r = await client.get(f"/reports/finalists.xlsx?job_id={job_id}")
    assert "Kandidat yang disarankan" in _cells(r.content) and "Tidak ada saran AI kali ini." not in _cells(r.content)


async def test_unknown_format_and_job(client, as_user, hr_user):
    as_user(hr_user)
    assert (await client.get("/reports/attention.csv")).status_code == 404
    job_id = await _two_finalists()
    assert (await client.get(f"/reports/finalists.csv?job_id={job_id}")).status_code == 404
    for bad in ("0b5e2c1a-7d3f-4e8a-9c6b-1f2e3d4c5b6a", "not-a-uuid"):
        r = await client.get(f"/reports/finalists.pdf?job_id={bad}")
        assert r.status_code == 404 and r.json() == {"detail": "Lowongan tidak ditemukan"}


async def test_requires_sign_in(client, db_pool):
    assert (await client.get("/reports/attention.xlsx")).status_code == 401
    assert (await client.get(f"/jobs/{await _open_job()}/pass-rates")).status_code == 401


async def test_pass_rates_note(client, as_user, hr_user, ceo_user):
    as_user(hr_user)
    for bad in ("0b5e2c1a-7d3f-4e8a-9c6b-1f2e3d4c5b6a", "not-a-uuid"):
        r = await client.get(f"/jobs/{bad}/pass-rates")
        assert r.status_code == 404 and r.json() == {"detail": "Lowongan tidak ditemukan"}
    r = await client.get(f"/jobs/{await _screened_job(1, 19)}/pass-rates")
    assert r.status_code == 200 and r.json() == {"screened": 19, "lines": []}
    as_user(ceo_user)
    r = await client.get(f"/jobs/{await _screened_job(2, 20)}/pass-rates")
    assert r.status_code == 200 and r.json() == {"screened": 20, "lines": [
        'Sedikit CV yang memenuhi "Menguasai Excel": 2 dari 20 yang dinilai (10%). Kalau tidak mutlak, pertimbangkan menjadikannya nilai tambah.'
    ]}


async def test_filename_header(client, as_user, hr_user):
    as_user(hr_user)
    r = await client.get("/reports/attention.xlsx")
    name = r.headers["content-disposition"]
    assert name.startswith('attachment; filename="Perlu perhatian, 20')
    assert "filename*=UTF-8''" + quote("Perlu perhatian, ", safe="") in name


async def test_filename_header_cannot_inject(client, as_user, hr_user, monkeypatch):
    as_user(hr_user)
    monkeypatch.setattr(pick, "_picker", lambda: Raises())
    title = 'Kepala "Keuangan" é\r\nX-Evil: 1\\'
    job_id = await _two_finalists(title)
    r = await client.get(f"/reports/finalists.pdf?job_id={job_id}")
    assert r.status_code == 200 and "x-evil" not in r.headers
    cd = r.headers["content-disposition"]
    fallback = cd.split('filename="')[1].split('"; filename*')[0]
    assert fallback.startswith("Perbandingan finalis, Kepala ") and "_" in fallback
    assert all(32 <= ord(c) < 127 and c not in '"\\' for c in fallback)
    assert "X-Evil" in fallback  # harmless inside the quoted text, no line break
    assert "%0D%0A" in cd and "%C3%A9" in cd


async def test_cors_exposes_content_disposition(client, db_pool):
    r = await client.options(
        "/reports/attention.xlsx",
        headers={"Origin": settings.web_origin, "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 200
    r = await client.get("/health", headers={"Origin": settings.web_origin})
    assert "Content-Disposition" in r.headers["access-control-expose-headers"]
