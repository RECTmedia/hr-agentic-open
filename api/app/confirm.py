"""The candidate's confirmation form API. No login: the link's token is the only key."""
import logging
import re
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from app import db
from app.config import settings
from app.confirm_token import token_hash
from app.pipeline import runner

log = logging.getLogger(__name__)
router = APIRouter(prefix="/confirm", tags=["candidate"])

GONE = "Tautan ini sudah tidak berlaku. Kalau masih berminat, balas email dari tim rekrutmen kami."
DONE = "Jawaban Anda sudah diterima. Tim HR akan menghubungi Anda."
MAX_SALARY = 1_000_000_000
# "bulan depan", "besok": meaningless on HR's card later. Fine once the text also carries a year ("Senin depan, 7 Desember 2026").
_RELATIVE = re.compile(r"\b(depan|besok|lusa|nanti|minggu ini|bulan ini|tahun ini|next|tomorrow)\b", re.IGNORECASE)


def relative_start(text: str | None) -> bool:
    return bool(text) and bool(_RELATIVE.search(text)) and not re.search(r"\b20\d\d\b", text)


class AnswerIn(BaseModel):
    interest: bool
    salary_min: int | None = Field(default=None, ge=0, le=MAX_SALARY)  # rupiah a month
    salary_max: int | None = Field(default=None, ge=0, le=MAX_SALARY)
    domicile: str | None = Field(default=None, max_length=200)
    start_date_text: str | None = Field(default=None, max_length=200)
    availability: list[str] = Field(default_factory=list, max_length=5)
    wants_hr: bool = False
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _complete(self):
        self.domicile = (self.domicile or "").strip() or None
        self.start_date_text = (self.start_date_text or "").strip() or None
        self.note = (self.note or "").strip() or None
        self.availability = [a.strip()[:100] for a in self.availability if a.strip()]
        if self.interest:
            missing = [n for n, v in (("salary_min", self.salary_min), ("domicile", self.domicile),
                                      ("start_date_text", self.start_date_text)) if v is None]
            if missing:
                raise ValueError(f"Required when interested: {', '.join(missing)}")
        if relative_start(self.start_date_text):
            raise ValueError("start_date_text must be a date or a month and year, not a relative time")
        if self.salary_min is not None and self.salary_max is not None and self.salary_max < self.salary_min:
            raise ValueError("salary_max is below salary_min")
        return self


def conflicts(answer: AnswerIn, job: dict) -> list[str]:
    """Code, not the AI, compares the answers with the job. A conflict only marks the card 'Perlu dicek'."""
    out = []
    if answer.salary_min is not None and job["job_salary_max"] is not None and answer.salary_min > job["job_salary_max"]:
        out.append("salary_above_range")
    place, home = (job["location"] or "").strip().lower(), (answer.domicile or "").lower()
    if place and home and place not in home and home not in place:
        out.append("domicile_differs")
    return out


async def _row(token: str) -> dict:
    row = await db.confirmation_by_token(token_hash(token))
    if row is None or row["expires_at"] < datetime.now(timezone.utc):
        raise HTTPException(410, GONE)
    return row


def _status(row: dict) -> str:
    if row["stage"] == "confirming":
        return "answered" if row["responded_at"] else "open"
    if row["stage"] in ("shortlisted", "interview_invited", "interview_booked", "offer"):
        return "done"
    return "closed"  # rejected, withdrawn, or moved back for review: nothing to fill in


@router.get("/{token}")
async def get_form(token: str):
    row = await _row(token)
    status = _status(row)
    if status == "closed":
        raise HTTPException(410, GONE)
    show = row["show_salary"] and (row["job_salary_min"] is not None or row["job_salary_max"] is not None)
    answers = None
    if status == "answered":
        answers = {k: row[k] for k in ("interest", "salary_min", "salary_max", "domicile", "start_date_text", "availability", "wants_hr", "note")}
    return {
        "status": status,
        "first_name": (row["name"] or "").split()[0] if row["name"] else None,
        "company": settings.company_name.strip() or None,
        "job_title": row["job_title"],
        "location": row["location"],
        "work_schedule": row["work_schedule"],
        "salary": {"min": row["job_salary_min"], "max": row["job_salary_max"]} if show else None,
        "answers": answers,
    }


@router.post("/{token}")
async def answer(token: str, body: AnswerIn):
    row = await _row(token)
    status = _status(row)
    if status == "done":
        raise HTTPException(409, DONE)
    if status == "closed":
        raise HTTPException(410, GONE)
    app_id = str(row["application_id"])
    salary_kind = None if body.salary_min is None else "range" if body.salary_max not in (None, body.salary_min) else "exact"
    raw = None if body.salary_min is None else f"{body.salary_min}" + (f"-{body.salary_max}" if salary_kind == "range" else "")
    first = await db.save_confirmation_answer(app_id, {
        **body.model_dump(), "salary_raw": raw, "salary_kind": salary_kind, "conflicts": conflicts(body, row),
    })
    await db.set_contact_state(app_id, "wants_hr" if body.wants_hr else "answered")
    # The first answer moves the run on; later ones only update what HR reads, except a change to "not interested".
    waiting = await runner.paused_step(app_id) == "wait_confirmation"  # also when a first answer's resume failed
    action = "withdrawn" if not body.interest else "answered" if first or waiting else None
    if action:
        try:
            await runner.resume(app_id, action, None)
        except runner.ActionNotAllowed:  # e.g. HR acted in the same moment: the answers are saved either way
            log.warning("confirmation %s for application %s not applied to the run", action, app_id)
    return {"status": "withdrawn" if not body.interest else "answered"}
