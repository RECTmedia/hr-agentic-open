import asyncio
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import db
from app.auth import User, current_user
from app.chat import queries
from app.reports import data, pick, render

router = APIRouter(prefix="/reports")
jobs_router = APIRouter()  # the job board's note lives under /jobs, outside the /reports prefix

MEDIA = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
NOT_ENOUGH = "Finalis belum cukup: sahkan minimal 2 kandidat Siap wawancara dulu."


def _disposition(name: str) -> str:
    # The ASCII fallback has no control character, quote or backslash, so a title cannot break out of the header.
    ascii_name = re.sub(r"[^\x20-\x7e]", "_", re.sub(r'[\x00-\x1f\x7f"\\]', "", name))
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


async def _file(kind: str, fmt: str, report: dict, ai_pick: dict | None) -> Response:
    make = render.to_xlsx if fmt == "xlsx" else render.to_pdf
    body = await asyncio.to_thread(make, kind, report, ai_pick)  # WeasyPrint is CPU-bound: keep the event loop free
    return Response(
        body, media_type=MEDIA[fmt],
        headers={"Content-Disposition": _disposition(render.filename(kind, report, fmt)), "Cache-Control": "no-store"},  # candidate data
    )


def _check_fmt(fmt: str) -> None:
    if fmt not in MEDIA:
        raise HTTPException(404, "Tidak ditemukan")


@router.get("/attention.{fmt}")
async def attention(fmt: str, _: User = Depends(current_user)):
    _check_fmt(fmt)
    return await _file("attention", fmt, await data.attention(), None)


@router.get("/finalists.{fmt}")
async def finalists(fmt: str, job_id: str, _: User = Depends(current_user)):
    _check_fmt(fmt)
    report = await data.finalists(job_id)
    if report is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    outcome = await pick.make_pick(report)
    if outcome.error == "not_enough":
        raise HTTPException(409, NOT_ENOUGH)
    return await _file("finalists", fmt, report, outcome.pick)  # any other pick failure: the report goes out without one


@jobs_router.get("/jobs/{job_id}/pass-rates")
async def pass_rates(job_id: str, _: User = Depends(current_user)):
    if not queries.is_uuid(job_id) or await db.get_job(job_id) is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    rates = await data.pass_rates(job_id)
    return {"screened": rates["screened"], "lines": data.jd_note_lines(rates)}
