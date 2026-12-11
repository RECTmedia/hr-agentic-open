import asyncio
import base64
import hashlib
import hmac
import json
import re
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from functools import partial
from typing import Literal
from uuid import UUID, uuid4

import psycopg
import resend
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from starlette.datastructures import FormData, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel, EmailStr, Field, HttpUrl, SecretStr, field_validator, model_validator

from app import phone as phone_mod
from app import ai_settings, calcom_api, company, inbound_email, integration_settings, karir_chat, portal_mcp
from app import activity, agents, calcom, candidate_chat, channels, chat_apply, confirm, confirm_token, db, email, fit, notify, storage, whatsapp
from app.agent import daily, email as daily_email
from app.ai import checklist as checklist_mod
from app.ai.evaluate import Weights
from app.ai.schemas import Checklist, Seniority
from app.auth import User, current_user, require_hr
from app.chat import actions as chat_actions, agent as chat_agent, routes as chat_routes
from app.config import settings
from app.pipeline import graph as graph_mod, runner
from app.reports import data as report_data, routes as report_routes
from app.reports.render import WIB
from app.reports import cost as report_cost
from app.ai import usage as ai_usage

log = logging.getLogger(__name__)

from app.cvfile import MAX_CV_BYTES, detect_cv_mime  # noqa: E402  (detect_cv_mime: also imported from here by scripts)
MAX_CV_FILES = 200


CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


async def checkpointer() -> AsyncPostgresSaver:
    # Strict serde: only LangGraph's safe types are revived, so a planted blob cannot import and call code.
    saver = AsyncPostgresSaver(db.pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
    await saver.setup()
    # setup() creates these in public, which PostgREST serves to the anon key. The API's role owns them, so RLS
    # with no policies shuts out anon and authenticated only.
    async with db.pool.connection() as conn:
        for t in CHECKPOINT_TABLES:
            await conn.execute(f"alter table {t} enable row level security")
            await conn.execute(f"revoke all on {t} from anon, authenticated")
    return saver


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.open_pool()
    await ai_settings.load()  # the model HR chose in Pengaturan, over api/.env
    await company.load()  # load the company name HR set, overriding COMPANY_NAME
    await integration_settings.load()
    saver = await checkpointer()
    runner.init(saver)
    chat_agent.init(saver)
    await chat_actions.fail_running_cards()  # one uvicorn worker: a card running at startup is orphaned
    for job_id in await db.open_job_ids():  # each Cal.com page offers only its job's free slots (6 Dec 2026)
        calcom_api.sync_later(job_id)
    await daily.fail_unfinished()
    await runner.recover_stuck()
    watcher = asyncio.create_task(calcom_api.watch())  # poll bookings every ~2 minutes, no outside cron needed
    yield
    watcher.cancel()
    await db.close_pool()


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_origin],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],  # the web on :3000 reads the file name from this API response
)
app.include_router(chat_routes.router)
app.include_router(confirm.router)
app.include_router(karir_chat.router)
app.include_router(report_routes.router)
app.include_router(report_routes.jobs_router)
app.include_router(integration_settings.router)


@app.get("/health")
async def health():
    return {"ok": True}


class JobDetailsIn(BaseModel):
    """Pay, place and hours. Not in the checklist: never scored, the candidate confirms them."""
    salary_min: int | None = Field(default=None, ge=0, le=1_000_000_000)  # rupiah per month
    salary_max: int | None = Field(default=None, ge=0, le=1_000_000_000)
    show_salary: bool = False
    location: str | None = Field(default=None, max_length=200)
    work_schedule: str | None = Field(default=None, max_length=500)

    @field_validator("location", "work_schedule")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @model_validator(mode="after")
    def _range(self):
        if self.salary_min is not None and self.salary_max is not None and self.salary_min > self.salary_max:
            raise ValueError("The lowest salary is above the highest")
        return self


class JobIn(JobDetailsIn):
    title: str
    kualifikasi: str
    persona: str


class ChecklistIn(BaseModel):
    checklist: Checklist


async def _draft_job(job_id: UUID) -> dict:
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] != "draft":
        raise HTTPException(409, "Lowongan sudah dikunci")
    return job


async def create_job_from_text(
    title: str, kualifikasi: str, persona: str, user: User, details: JobDetailsIn | None = None,
    checklist: checklist_mod.Checklist | None = None,
) -> dict:
    """The body of POST /jobs, shared with the chat assistant's draft_job card. checklist: one already made and shown
    to HR (the auto_recruit card), saved as it is."""
    if checklist is not None:
        job = await db.create_job(title, kualifikasi, persona, checklist, user.id, details.model_dump() if details else None)
        return {"id": str(job["id"]), "status": job["status"], "checklist": job["checklist"]}
    try:
        with ai_usage.tracked() as cb:
            generated = await checklist_mod.generate_checklist(kualifikasi, persona)
    except checklist_mod.ChecklistError as e:
        await db.record_ai_run("checklist", settings.llm_model, ok=False, error=str(e), usage=ai_usage.totals(cb))
        raise HTTPException(502, "Checklist gagal dibuat. Coba lagi.")
    result = checklist_mod.fairness_guard(generated)
    job = await db.create_job(title, kualifikasi, persona, result, user.id, details.model_dump() if details else None)
    await db.record_ai_run(
        "checklist", settings.llm_model, ok=True, job_id=str(job["id"]), output=result.model_dump(), usage=ai_usage.totals(cb)
    )
    return {"id": str(job["id"]), "status": job["status"], "checklist": job["checklist"]}


@app.post("/jobs", status_code=201)
async def create_job(body: JobIn, user: User = Depends(require_hr)):
    return await create_job_from_text(body.title, body.kualifikasi, body.persona, user, JobDetailsIn(**body.model_dump()))


@app.get("/jobs/{job_id}/ai-cost")
async def job_ai_cost(job_id: UUID, _: User = Depends(current_user)):
    """What this job's AI work cost so far, in rupiah, and per candidate approved as Siap wawancara."""
    cost = (await report_data.ai_costs([str(job_id)])).get(str(job_id))
    if cost is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    return {**report_cost.cost_idr(cost), "ready": cost["ready"]}


@app.get("/applications/{application_id}/trail")
async def application_trail(application_id: UUID, _: User = Depends(current_user)):
    """This candidate's steps, each labelled with the role that did it, and what they wait for now."""
    steps = await activity.trail(str(application_id))
    if steps is None:
        raise HTTPException(404, "Lamaran tidak ditemukan")
    return {"steps": steps}


@app.get("/activity/today")
async def activity_today(_: User = Depends(current_user)):
    """Today's work per role (WIB), for Home."""
    return await activity.today()


class AutoAdvanceIn(BaseModel):
    enabled: bool
    level: Literal["ketat", "longgar"] | None = None  # None keeps the job's level


@app.put("/jobs/{job_id}/auto-advance")
async def put_auto_advance(job_id: UUID, body: AutoAdvanceIn, _: User = Depends(require_hr)):
    """Configure automatic candidate outreach (ketat: Rekomendasi kuat; longgar: also Perlu dicek);
    HR still approves and invites with one click."""
    row = await db.set_auto_advance(str(job_id), body.enabled, body.level)
    if not row:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    return {"id": str(job_id), "auto_advance": row["auto_advance"], "auto_level": row["auto_level"]}


@app.put("/jobs/{job_id}/details")
async def put_job_details(job_id: UUID, body: JobDetailsIn, _: User = Depends(require_hr)):
    """Editable at any time, also after the checklist is locked: these fields are not part of it."""
    if not await db.set_job_details(str(job_id), body.model_dump()):
        raise HTTPException(404, "Lowongan tidak ditemukan")
    return {"id": str(job_id), **body.model_dump()}


class ScoringIn(BaseModel):
    """Configure how candidates of this job are weighed, and which Perlu dicek ones the agent contacts by itself."""
    seniority: Seniority | None = None
    weights: Weights | None = None  # None: the seniority's defaults
    contact_min_score: int = Field(default=60, ge=0, le=100)
    contact_min_coverage: int = Field(default=60, ge=0, le=100)


@app.put("/jobs/{job_id}/scoring")
async def put_scoring(job_id: UUID, body: ScoringIn, _: User = Depends(require_hr)):
    """Any time, also after the job opens: stored scores are recomputed by code, never by the AI again."""
    n = await db.set_scoring(str(job_id), body.seniority, body.weights.model_dump() if body.weights else None,
                             body.contact_min_score, body.contact_min_coverage)
    if n is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    return {"id": str(job_id), "recomputed": n, **body.model_dump()}


@app.put("/jobs/{job_id}/checklist")
async def put_checklist(job_id: UUID, body: ChecklistIn, _: User = Depends(require_hr)):
    await _draft_job(job_id)
    unfair = checklist_mod.find_unfair(body.checklist.items)
    if unfair:
        raise HTTPException(422, {"unfair": unfair})
    await db.update_checklist(str(job_id), body.checklist)
    return {"id": str(job_id), "checklist": body.checklist}


class SlotIn(BaseModel):
    start_at: datetime
    minutes: int = Field(default=30, ge=15, le=240)

    @field_validator("start_at")
    @classmethod
    def _aware_future(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("start_at needs a time zone")
        if v <= datetime.now(timezone.utc):
            raise ValueError("start_at must be in the future")
        return v


def _slot_view(s: dict) -> dict:
    return {**s, "start_at": s["start_at"].isoformat(), "end_at": s["end_at"].isoformat()}


@app.get("/jobs/{job_id}/slots")
async def list_slots(job_id: UUID, _: User = Depends(current_user)):
    """Decision 5 Dec 2026: the job's interview slots from now on, booked ones with the candidate's name.
    Meeting links come only from Cal.com (owner, 5 Dec 2026): HR no longer types a Meet or Zoom link."""
    return {"slots": [_slot_view(s) for s in await db.job_slots(str(job_id))]}


@app.post("/jobs/{job_id}/slots", status_code=201)
async def add_slot(job_id: UUID, body: SlotIn, user: User = Depends(require_hr)):
    """A new free slot. Candidates already approved whose invite waited for a slot are invited now."""
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] == "closed":
        raise HTTPException(409, "Lowongan sudah ditutup")
    slot = await db.add_slot(str(job_id), body.start_at, body.start_at + timedelta(minutes=body.minutes))
    if slot is None:
        raise HTTPException(409, "Sudah ada slot pada jam itu")
    calcom_api.sync_later(str(job_id))
    waiting = await db.shortlisted_waiting(str(job_id))
    for app_id in waiting:  # in the background: HR's click returns at once
        runner.resume_later(app_id, "invite", user.id)
    return {"slot": _slot_view(slot), "invites_sent": len(waiting)}


@app.delete("/jobs/{job_id}/slots/{slot_id}")
async def delete_slot(job_id: UUID, slot_id: UUID, _: User = Depends(require_hr)):
    if not await db.delete_free_slot(str(job_id), str(slot_id)):
        raise HTTPException(409, "Slot ini sudah dipilih kandidat atau tidak ada")
    calcom_api.sync_later(str(job_id))
    return {"deleted": str(slot_id)}


@app.post("/applications/{application_id}/check-booking")
async def check_booking(application_id: UUID, _: User = Depends(require_hr)):
    """W5 "Cek booking sekarang": the same check as the 2-minute watch, at once."""
    if not (await calcom_api.config())["api_key"]:
        raise HTTPException(400, "Isi API key Cal.com di Pengaturan dulu, atau pakai Tandai sudah terjadwal.")
    try:
        await calcom_api.check_now()
    except calcom_api.CalcomError as e:
        raise HTTPException(502, str(e)) from e
    latest = await db.latest_interview(str(application_id))
    return {"booked": bool(latest and latest["status"] == "booked")}


class ManualBookingIn(BaseModel):
    start_at: datetime
    meeting_url: HttpUrl | None = None

    @field_validator("start_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("start_at needs a time zone")
        return v

    @field_validator("meeting_url")
    @classmethod
    def _https(cls, v: HttpUrl | None) -> HttpUrl | None:
        if v is not None and v.scheme != "https":
            raise ValueError("meeting_url must be https")
        return v


@app.post("/applications/{application_id}/mark-booked")
async def mark_booked(application_id: UUID, body: ManualBookingIn, user: User = Depends(require_hr)):
    """W5 "Tandai sudah terjadwal": HR's fallback when Cal.com can't be checked. Same step as a real booking, so
    Bahan wawancara follows. A later Cal.com booking for this candidate is then "not waiting" and changes nothing."""
    aid = str(application_id)
    latest = await db.latest_interview(aid)
    if "booked" not in await runner.allowed_actions(aid):
        raise HTTPException(409, "Kandidat ini tidak sedang menunggu jadwal wawancara.")
    if latest and latest["status"] == "booked":  # stored, but a restart cut in before the run resumed: finish it
        runner.resume_later(aid, "booked", user.id)
        return {"ok": True}
    # shortcut: two clicks in the same instant could both pass the check; the button is disabled while it runs
    await db.upsert_interview(aid, f"manual-{uuid4()}", body.start_at, None, str(body.meeting_url) if body.meeting_url else None)
    runner.resume_later(aid, "booked", user.id)
    return {"ok": True}


class InterviewLinkIn(BaseModel):
    url: HttpUrl


@app.put("/jobs/{job_id}/interview-link")
async def put_interview_link(job_id: UUID, body: InterviewLinkIn, _: User = Depends(require_hr)):
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] == "closed":
        raise HTTPException(409, "Lowongan sudah ditutup")
    if body.url.scheme != "https":
        raise HTTPException(422, "Link wawancara harus diawali https://")
    await db.set_interview_link(str(job_id), str(body.url))
    return {"id": str(job_id), "interview_link": str(body.url)}


@app.post("/jobs/{job_id}/close")
async def close_job(job_id: UUID, _: User = Depends(require_hr)):
    """Closes an open job for good: no new applications, and it leaves Home. Only once nobody is still in progress,
    so no candidate is left waiting in a job HR can no longer see."""
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] != "open":
        raise HTTPException(409, "Lowongan tidak sedang dibuka")
    if n := await db.in_progress_count(str(job_id)):
        raise HTTPException(409, f"Masih ada {n} kandidat yang sedang diproses. Selesaikan atau tolak dulu.")
    await db.close_job(str(job_id))
    return {"id": str(job_id), "status": "closed"}


@app.post("/jobs/{job_id}/lock")
async def lock_job(job_id: UUID, _: User = Depends(require_hr)):
    await _draft_job(job_id)
    await db.lock_job(str(job_id))
    link = await calcom_api.ensure_interview_link(str(job_id))  # Cal.com set in Pengaturan: its booking page
    return {"id": str(job_id), "status": "open", "interview_link": link}


@app.post("/jobs/{job_id}/interview-link/auto")
async def auto_interview_link(job_id: UUID, _: User = Depends(require_hr)):
    """Makes this job's booking page in Cal.com and sets it as the interview link (replacing the current one)."""
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] == "closed":
        raise HTTPException(409, "Lowongan sudah ditutup")
    try:
        url = await calcom_api.create_interview_page(str(job_id), job["title"])
    except calcom_api.CalcomError as e:
        raise HTTPException(502, str(e))
    await db.set_interview_link(str(job_id), url)
    return {"id": str(job_id), "interview_link": url}


class CalcomSettings(BaseModel):
    api_key: str | None = Field(default=None, max_length=300)  # None or "": keep the saved key
    clear_key: bool = False
    length: int = Field(default=30, ge=10, le=240)
    webhook_secret: SecretStr | None = None


def _calcom_view(saved: dict) -> dict:
    cfg = calcom_api.resolve(saved)
    return {
        "key_set": bool(cfg["api_key"]), "length": cfg["length"], "source": cfg["source"],
        "webhook_secret_source": integration_settings.secret_source("calcom_webhook_secret", saved),
    }


@app.get("/settings/calcom")
async def get_calcom_settings(_: User = Depends(require_hr)):
    return _calcom_view(await db.get_setting(calcom_api.KEY) or {})


@app.put("/settings/calcom")
async def put_calcom_settings(body: CalcomSettings, user: User = Depends(require_hr)):
    key = (body.api_key or "").strip()
    if key and (not key.startswith("cal_") or any(c.isspace() for c in key)):
        raise HTTPException(422, "API key Cal.com diawali cal_ dan tanpa spasi.")
    async with integration_settings.LOCKS[calcom_api.KEY]:
        saved = await db.get_setting(calcom_api.KEY) or {}
        if "webhook_secret" in body.model_fields_set:
            secret = body.webhook_secret.get_secret_value() if body.webhook_secret is not None else None
            saved = integration_settings.update(calcom_api.KEY, saved, {"calcom_webhook_secret": secret})
        saved["api_key"] = key or ("" if body.clear_key else saved.get("api_key", ""))
        saved["length"] = body.length
        await db.set_setting(calcom_api.KEY, saved, user.id)
        integration_settings.apply(calcom_api.KEY, saved)
    return _calcom_view(saved)


@app.post("/settings/calcom/test")
async def test_calcom_settings(_: User = Depends(require_hr)):
    try:
        profile = await calcom_api.me()
    except calcom_api.CalcomError as e:
        raise HTTPException(502, str(e))
    return {"username": profile.get("username")}


async def _read_cv(f: UploadFile) -> tuple[bytes, str | None, str | None]:
    """(data, mime, reject_reason): reads at most 10 MB + 1 byte, enough to tell it is too big."""
    data = await f.read(MAX_CV_BYTES + 1)
    mime = detect_cv_mime(data)
    if mime is None:
        return data, None, "Bukan PDF atau gambar"
    if len(data) > MAX_CV_BYTES:
        return data, mime, "Lebih dari 10 MB"
    return data, mime, None


def _uploaded(form: FormData, field: str) -> list[UploadFile]:
    files = [f for f in form.getlist(field) if isinstance(f, UploadFile)]
    if not files:
        raise HTTPException(422, "Lampirkan minimal satu file.")
    return files


# The upload routes take the raw Request and read the form inside, after require_hr and the
# cheap checks. An UploadFile parameter would make FastAPI read the whole body before any
# dependency runs, so anyone could make the server spool files without signing in.


@app.post("/intake/applications", status_code=201)
async def intake_application(request: Request):
    """Receive one application from an external job portal, screened automatically with no HR action.
    Multipart: job_id or external_job_ref, external_id, name, email, phone, consent=true, cv (PDF or image, 10 MB)."""
    secret = settings.intake_secret
    if not secret:
        raise HTTPException(503, "Intake secret is not configured")
    # bytes: compare_digest on str raises on non-ASCII, and a header can carry any latin-1 byte
    if not hmac.compare_digest(request.headers.get("X-Intake-Secret", "").encode("latin-1"), secret.encode()):
        raise HTTPException(401, "Bad secret")
    async with request.form(max_files=1, max_fields=12) as form:
        raw = {k: str(form.get(k) or "").strip() for k in ("job_id", "external_job_ref", "source", "external_id", "name", "email", "phone", "consent")}
        if len(raw["external_id"]) > 200:  # cut, two different ids could collide
            raise HTTPException(422, "external_id is longer than 200 characters")
        text = {k: v[:300] for k, v in raw.items()}
        if text["consent"].lower() != "true":
            raise HTTPException(422, "The candidate's consent is required")
        if not text["external_id"]:
            raise HTTPException(422, "external_id is required")
        # before the job checks: a retry after the job closed must still learn its application exists
        if existing := await db.application_by_external_id("portal", text["external_id"]):
            return JSONResponse({"application_id": existing, "status": "duplicate"}, status_code=200)
        job = (await db.get_job(text["job_id"]) if _is_uuid(text["job_id"])
               else await db.job_by_external_ref(text["external_job_ref"]) if text["external_job_ref"] else None)
        if job is None:
            raise HTTPException(404, "Job not found")
        if job["status"] != "open":
            raise HTTPException(409, "Job is not open")
        [f] = _uploaded(form, "cv")
        override = {k: text[k] for k in ("name", "email", "phone") if text[k]}
        application_id, status = await _store_application(job, f, "portal", text["external_id"], override)
    if status == "duplicate":
        return JSONResponse({"application_id": application_id, "status": "duplicate"}, status_code=200)
    return {"application_id": application_id, "status": "received"}


async def _store_application(job: dict, f: UploadFile, source: str, external_id: str, override: dict) -> tuple[str, str]:
    """A self-arriving application (portal or /karir): store the CV, create the row, start screening.
    ("id", "received"), or ("id", "duplicate") when the same (source, external_id) won a race."""
    data, mime, reason = await _read_cv(f)
    if reason:
        raise HTTPException(415 if mime is None else 413, reason)
    return await store_cv_application(job, data, mime, f.filename or "cv", source, external_id, override)


async def store_cv_application(job: dict, data: bytes, mime: str, filename: str, source: str, external_id: str,
                               override: dict) -> tuple[str, str]:
    """Store a checked CV, create its application and start screening (portal, /karir, the portal import card)."""
    path = f"{job['id']}/{uuid4().hex}"
    await storage.upload_cv(path, data, mime)
    try:
        application_id = await db.create_application(
            str(job["id"]), path, filename, mime, source, external_id, override, consent=True
        )
    except Exception as e:  # no application row: don't keep the CV (personal data with no record of it)
        try:
            await storage.remove_cv(path)
        except Exception:
            log.error("could not remove an orphan CV upload")
        if isinstance(e, psycopg.errors.UniqueViolation):  # the same application sent twice at once
            return await db.application_by_external_id(source, external_id), "duplicate"
        raise
    runner.start_screening(application_id)
    return application_id, "received"


async def screen_stored_cv(job: dict, path: str, mime: str, filename: str, source: str, external_id: str | None,
                           override: dict) -> str:
    """An application for a CV already in storage (one sent by WhatsApp or email, after consent): created and screened."""
    application_id = await db.create_application(str(job["id"]), path, filename, mime, source, external_id, override, consent=True)
    runner.start_screening(application_id)
    return application_id


async def keep_chat_cv(channel: str, contact: str, data: bytes | None, filename: str, message_id: str | None) -> str | None:
    """A file sent by WhatsApp or email, kept as this contact's pending CV. Returns why it could not be kept
    ("too_big", "not_a_cv": not a PDF or image, "not_cv_content": a PDF or image that is not a CV), "cv_replaced" when it
    is the CV we asked for after screening found the first file was not one, or None. With Balas otomatis off nothing
    is stored: no one would answer or use it."""
    if data is None or len(data) > MAX_CV_BYTES:
        return "too_big"
    mime = detect_cv_mime(data)
    if mime is None:
        return "not_a_cv"
    waiting = await db.cv_requested_application(channel, contact)  # asked for by us: the switch is about strangers
    if waiting is None and not await candidate_chat.stranger_replies_on():
        return None
    if not await chat_apply.looks_like_cv(data, mime):  # a screenshot or another document: ask for the CV instead
        return "not_cv_content"
    if waiting and "rescreen" in await runner.allowed_actions(waiting["id"]):
        await storage.upload_cv(waiting["cv_path"], data, mime)
        await db.replace_cv(waiting["id"], filename or "cv", mime)  # also closes the request
        runner.resume_later(waiting["id"], "rescreen", None)  # screening takes a while: not inside the webhook
        return "cv_replaced"
    path = f"chat/{uuid4().hex}"
    await storage.upload_cv(path, data, mime)
    await db.add_chat_cv(channel, contact, path, mime, filename or "cv", message_id)
    return None


def _public_job(j: dict) -> dict:
    pay = {"min": j["salary_min"], "max": j["salary_max"]} if j["salary_min"] is not None or j["salary_max"] is not None else None
    return {"id": j["id"], "title": j["title"], "kualifikasi": j["kualifikasi"], "location": j["location"],
            "work_schedule": j["work_schedule"], "salary": pay}


async def _logo_url() -> str | None:
    found = await company.logo()
    return f"/public/logo?v={found[2]}" if found else None


@app.get("/public/jobs")
async def public_jobs():
    """The careers page's list of open jobs. No login."""
    return {"company": settings.company_name or None, "logo": await _logo_url(),
            "jobs": [_public_job(j) for j in await db.open_jobs_public()]}


@app.get("/public/logo")
async def public_logo():
    """The logo HR uploaded, served with the type sniffed at upload; nosniff so a browser never reinterprets it."""
    found = await company.logo()
    if not found:
        raise HTTPException(404, "Belum ada logo")
    return Response(found[0], media_type=found[1],
                    headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


@app.get("/public/jobs/{job_id}")
async def public_job(job_id: UUID):
    rows = await db.open_jobs_public(str(job_id))
    if not rows:
        raise HTTPException(404, "Lowongan tidak ditemukan atau sudah ditutup")
    return {"company": settings.company_name or None, "logo": await _logo_url(), "job": _public_job(rows[0])}


_recent_public: list[float] = []  # shortcut: per-process window; with several API workers each counts alone
_inflight_public = 0  # accepted /karir requests not yet stored: counted against the daily cap too
MAX_PUBLIC_BODY = MAX_CV_BYTES + 256 * 1024  # one CV plus the form's small fields


@app.post("/public/jobs/{job_id}/apply", status_code=201)
async def public_apply(job_id: UUID, request: Request):
    """A candidate applies on /karir. Multipart: name, email, phone (WhatsApp), consent=true, cv, ref_code (a
    trap only bots fill; not a name autofill knows). One application per email per job; a daily cap and a
    per-minute cap keep the AI cost bounded. No per-IP limit on purpose: a demo audience shares one Wi-Fi address."""
    global _inflight_public
    # Unauthenticated: refuse an oversized or unsized body before anything is spooled to disk.
    try:
        size = int(request.headers.get("content-length", ""))
    except ValueError:
        raise HTTPException(411, "Ukuran lamaran tidak diketahui. Kirim ulang dari formulir.")
    if size > MAX_PUBLIC_BODY:
        raise HTTPException(413, "CV lebih dari 10 MB.")
    rows = await db.open_jobs_public(str(job_id))
    if not rows:
        raise HTTPException(404, "Lowongan tidak ditemukan atau sudah ditutup")
    job = {"id": rows[0]["id"]}
    now = datetime.now(timezone.utc)
    start_of_day = datetime.combine(now.astimezone(WIB).date(), datetime.min.time(), WIB)
    today = await db.applications_since("karir", start_of_day)
    # From here to the reservation there is no await, so parallel requests can't all pass the same check.
    _recent_public[:] = [t for t in _recent_public if t > now.timestamp() - 60]
    if len(_recent_public) >= settings.public_apply_per_minute:
        raise HTTPException(429, "Sedang banyak lamaran masuk. Coba lagi dalam satu menit.")
    if today + _inflight_public >= settings.public_apply_daily_limit:
        raise HTTPException(429, "Kuota lamaran hari ini sudah penuh. Silakan coba lagi besok.")
    slot = now.timestamp()
    _recent_public.append(slot)
    _inflight_public += 1
    stored = False
    try:
        async with request.form(max_files=1, max_fields=8) as form:
            text = {k: str(form.get(k) or "").strip()[:300] for k in ("name", "email", "phone", "consent", "ref_code")}
            if text["ref_code"]:  # a bot filled the hidden field: look accepted, store nothing
                return JSONResponse({"status": "received"}, status_code=201)
            errors = {}
            if not text["name"] or len(text["name"]) > 100:
                errors["name"] = "Isi nama lengkap Anda."
            if not email.is_valid_address(text["email"]):
                errors["email"] = "Isi alamat email yang benar, misalnya nama@gmail.com."
            phone = phone_mod.normalize(text["phone"])
            if not phone:
                errors["phone"] = "Isi nomor WhatsApp Indonesia, misalnya 0812 3456 7890."
            if text["consent"].lower() != "true":
                errors["consent"] = "Centang persetujuan agar lamaran bisa kami proses."
            if errors:
                return JSONResponse({"detail": "Periksa isian Anda.", "errors": errors}, status_code=422)
            external_id = f"{job['id']}:{text['email'].lower()}"
            if await db.application_by_external_id("karir", external_id):
                return JSONResponse({"status": "duplicate"}, status_code=200)
            [f] = _uploaded(form, "cv")
            override = {"name": text["name"], "email": text["email"], "phone": phone}
            _, status = await _store_application(job, f, "karir", external_id, override)
            stored = status == "received"
    finally:
        _inflight_public -= 1  # stored rows are counted by the database from now on
        if not stored and slot in _recent_public:  # rejected or failed: give the minute's slot back
            _recent_public.remove(slot)
    return JSONResponse({"status": status}, status_code=201 if status == "received" else 200)


class PortalSettings(BaseModel):
    url: str = Field(max_length=500)
    token: str | None = Field(default=None, max_length=512)  # None or "": keep the saved token
    clear_token: bool = False
    dummy_email: str | None = Field(default=None, max_length=320)  # None: keep saved; "": override to empty
    clear_dummy_email: bool = False


def _portal_view(cfg: dict) -> dict:
    # the token is write-only: the page learns whether one is saved, never its value
    return {
        "url": cfg["url"],
        "token_set": bool(cfg["token"]),
        "source": cfg["source"],
        "dummy_email": cfg["dummy_email"],
        "dummy_email_source": cfg["dummy_email_source"],
    }


@app.get("/settings/portal")
async def get_portal_settings(_: User = Depends(require_hr)):
    """The CV portal's MCP connection, as Pengaturan shows it."""
    return _portal_view(await portal_mcp.config())


@app.put("/settings/portal")
async def put_portal_settings(body: PortalSettings, user: User = Depends(require_hr)):
    url = body.url.strip()
    same_env = bool(settings.mcp_cv_url) and url == settings.mcp_cv_url
    if url and not portal_mcp.valid_url(url) and not same_env:
        raise HTTPException(422, "Alamat harus diawali https:// (atau http://localhost saat uji coba).")
    token = (body.token or "").strip()
    if token and (len(token) < 16 or any(c.isspace() for c in token)):
        raise HTTPException(422, "Token terlalu pendek atau berisi spasi.")
    saved = await db.get_setting(portal_mcp.KEY) or {}
    same_place = portal_mcp.origin(url) == portal_mcp.origin(saved.get("url", ""))
    # the saved token is only ever sent to the address it was saved for: a new address needs its own token
    keep = "" if body.clear_token or not same_place else saved.get("token", "")
    new_saved: dict[str, str] = {"url": url, "token": token or keep}
    if not body.clear_dummy_email:
        if body.dummy_email is None:
            if "dummy_email" in saved:
                new_saved["dummy_email"] = saved["dummy_email"]
        else:
            addr = body.dummy_email.strip()
            if addr and not email.is_valid_address(addr):
                raise HTTPException(422, "Masukkan alamat email yang valid untuk email dummy CV.")
            if addr != settings.mcp_cv_email:
                new_saved["dummy_email"] = addr
    await db.set_setting(portal_mcp.KEY, new_saved, user.id)
    return _portal_view(await portal_mcp.config())


@app.post("/settings/portal/test")
async def test_portal_settings(_: User = Depends(require_hr)):
    """Asks the portal for its catalog: proves the address, the token and the MCP tools in one call."""
    try:
        catalog = await portal_mcp.call("cv_catalog")
    except portal_mcp.PortalError as e:
        raise HTTPException(502, str(e))
    positions = catalog.get("positions") if isinstance(catalog, dict) else None
    return {"total": catalog.get("total") if isinstance(catalog, dict) else None,
            "positions": len(positions) if isinstance(positions, dict) else None}


class AiSettings(BaseModel):
    model: str = Field(default="", max_length=200)  # "" falls back to LLM_MODEL in api/.env
    api_key: str | None = Field(default=None, max_length=300)  # None or "": keep the saved key
    clear_key: bool = False
    input_usd_per_m: float | None = Field(default=None, ge=0, le=1000)
    output_usd_per_m: float | None = Field(default=None, ge=0, le=1000)
    structured_method: Literal["json_schema", "function_calling"] | None = None


@app.get("/settings/ai")
async def get_ai_settings(_: User = Depends(require_hr)):
    """The OpenRouter model and key every AI step uses."""
    return ai_settings.view(await db.get_setting(ai_settings.KEY))


@app.put("/settings/ai")
async def put_ai_settings(body: AiSettings, user: User = Depends(require_hr)):
    model = body.model.strip()
    if model and not re.fullmatch(r"[\w.-]+/[\w.:-]+", model):
        raise HTTPException(422, "Tulis ID model OpenRouter, misalnya openai/gpt-6-luna.")
    key = (body.api_key or "").strip()
    if key and (len(key) < 20 or any(c.isspace() for c in key)):
        raise HTTPException(422, "API key terlalu pendek atau berisi spasi.")
    saved = await db.get_setting(ai_settings.KEY) or {}
    chosen = {
        "llm_model": model,
        "openrouter_api_key": key or ("" if body.clear_key else saved.get("openrouter_api_key", "")),
        "llm_input_usd_per_m": body.input_usd_per_m, "llm_output_usd_per_m": body.output_usd_per_m,
        "llm_structured_method": body.structured_method,
    }
    # the form sends every field; a value equal to .env is not a choice, so a later .env change still applies
    value = {f: (None if v == ai_settings.env(f) else v) for f, v in chosen.items()}
    await db.set_setting(ai_settings.KEY, value, user.id)
    ai_settings.apply(value)
    chat_agent.refresh()
    return ai_settings.view(value)


@app.post("/settings/ai/test")
async def test_ai_settings(_: User = Depends(require_hr)):
    """One tiny call with the current model and key (a few tokens, not recorded as a screening)."""
    import openai

    from app.ai.llm import get_llm

    try:
        llm = get_llm()
        llm.max_tokens = 5
        await llm.ainvoke("Balas hanya dengan: OK")
    except openai.AuthenticationError:
        raise HTTPException(502, "OpenRouter menolak API key. Periksa key di Pengaturan.")
    except openai.NotFoundError:
        raise HTTPException(502, f"OpenRouter tidak mengenal model {settings.llm_model!r}.")
    except openai.BadRequestError:
        raise HTTPException(502, f"OpenRouter menolak permintaan ke {settings.llm_model!r}: periksa ID model dan saldo kredit.")
    except Exception as e:
        log.warning("AI settings test failed: %s", type(e).__name__)
        raise HTTPException(502, "OpenRouter tidak bisa dihubungi atau belum ada API key.")
    return {"model": settings.llm_model, "ok": True}


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


@app.post("/jobs/{job_id}/cvs")
async def upload_cvs(job_id: UUID, request: Request, _: User = Depends(require_hr)):
    job = await db.get_job(str(job_id))
    if job is None:
        raise HTTPException(404, "Lowongan tidak ditemukan")
    if job["status"] != "open":
        raise HTTPException(409, "Lowongan tidak sedang dibuka")
    # One file over the limit still parses, so HR gets the 413 below; far more stops at 400.
    async with request.form(max_files=MAX_CV_FILES + 1, max_fields=10) as form:
        return await _store_cvs(job_id, _uploaded(form, "files"))


async def _store_cvs(job_id: UUID, files: list[UploadFile]) -> dict:
    if len(files) > MAX_CV_FILES:
        raise HTTPException(413, f"Paling banyak {MAX_CV_FILES} file per unggahan")
    accepted, rejected = [], []
    for f in files:
        name = f.filename or ""
        data, mime, reason = await _read_cv(f)
        if reason is None:
            path = f"{job_id}/{uuid4().hex}"
            try:
                await storage.upload_cv(path, data, mime)
                application_id = await db.create_application(str(job_id), path, name, mime)
            except Exception:  # one bad file must not hide the files already accepted
                log.exception("could not store CV %s", name)
                reason = "Unggahan gagal"
        if reason:
            rejected.append({"filename": name, "reason": reason})
            continue
        runner.start_screening(application_id)
        accepted.append({"application_id": application_id, "filename": name})
    return {"accepted": accepted, "rejected": rejected}


async def _application(application_id: UUID) -> dict:
    application = await db.get_application(str(application_id))
    if application is None:
        raise HTTPException(404, "Lamaran tidak ditemukan")
    return application


@app.post("/applications/{application_id}/cv")
async def replace_cv(application_id: UUID, request: Request, user: User = Depends(require_hr)):
    application = await _application(application_id)
    # Check before replacing the file: the stored CV must not change unless a rescreen follows.
    if "rescreen" not in await runner.allowed_actions(str(application_id)):
        raise HTTPException(409, "Status kandidat sudah berubah. Muat ulang halaman.")
    async with request.form(max_files=1, max_fields=10) as form:
        file = _uploaded(form, "file")[0]
        filename = file.filename or ""
        data, mime, reason = await _read_cv(file)
    if reason:
        raise HTTPException(415 if mime is None else 413, reason)
    await storage.upload_cv(application["cv_path"], data, mime)
    await db.replace_cv(str(application_id), filename, mime)
    try:
        await runner.resume(str(application_id), "rescreen", user.id)
    except runner.ActionNotAllowed:
        raise HTTPException(409, "Status kandidat sudah berubah. Muat ulang halaman.")
    return {"application_id": str(application_id)}


class EmailIn(BaseModel):
    email: EmailStr


@app.post("/applications/{application_id}/email")
async def set_email(application_id: UUID, body: EmailIn, _: User = Depends(require_hr)):
    await _application(application_id)
    await db.set_candidate_email(str(application_id), body.email)
    return {"application_id": str(application_id), "email": body.email}


class PhoneIn(BaseModel):
    phone: str = Field(max_length=40)


@app.post("/applications/{application_id}/phone")
async def set_phone(application_id: UUID, body: PhoneIn, _: User = Depends(require_hr)):
    """HR adds the candidate's WhatsApp number (e.g. a portal CV without one)."""
    await _application(application_id)
    e164 = phone_mod.normalize(body.phone)
    if not e164:
        raise HTTPException(422, "Masukkan nomor WhatsApp Indonesia, misalnya 0812 3456 7890.")
    await db.set_candidate_phone(str(application_id), body.phone.strip(), e164)
    return {"application_id": str(application_id), "phone": e164}


class ActionIn(BaseModel):
    # rescreen: same file, after an AI error. "booked" is not here: only the Cal.com webhook books.
    # answered / withdrawn / no_response are not here either: only the candidate's form and the cron send them.
    action: Literal[
        "shortlist", "reject", "undo", "rescreen", "invite", "resend", "offer", "rebrief", "approve", "approve_invite", "ask_again"
    ]


async def apply_action(application_id: str, action: str, user: User) -> None:
    """A board action on one application, as the board's button runs it; the chat's Confirm runs it too."""
    application = await _application(application_id)
    if user.role != "hr":  # HR runs the whole hiring flow, the interview decision included
        raise HTTPException(403, "Khusus HR")
    if action == "offer" and settings.demo_stop_at_interview:
        raise HTTPException(409, "Penawaran dimatikan di demo ini")
    step = await runner.paused_step(application_id)
    if action == "approve" and step == "hr_approve":  # decision 5 Dec 2026: approving always sends the invite
        action = "approve_invite"
    contacts = action in ("shortlist", "invite", "resend", "ask_again", "approve_invite")
    if contacts and application["opted_out_at"]:
        raise HTTPException(409, "Kandidat meminta tidak dihubungi lagi (STOP)")
    if contacts and not notify.reachable(application):
        raise HTTPException(409, "Tambahkan email atau nomor WhatsApp dulu" if whatsapp.configured() else "Tambahkan email dulu")
    if action == "resend" and step == "interview_decision":
        interview = await db.latest_interview(application_id)
        if interview is None or interview["status"] != "cancelled":
            raise HTTPException(409, "Wawancara ini tidak dibatalkan")
    try:  # no allowed_actions pre-check: resume() retries a failed step first
        if action == "approve_invite" and "approve_invite" not in await runner.allowed_actions(application_id):
            # legacy paused state at hr_approve: its stored list lacks approve_invite, so run the two steps it has
            await runner.resume(application_id, "approve", user.id, step)
            state = await runner.resume(application_id, "invite", user.id, "wait_next_stage")
        else:
            state = await runner.resume(application_id, action, user.id, step)
    except runner.ActionNotAllowed:
        raise HTTPException(409, "Status kandidat sudah berubah. Muat ulang halaman.")
    if state.get("invite_error") == graph_mod.NO_SLOTS:
        raise HTTPException(409, "Sudah disahkan: Siap wawancara. Undangan menunggu slot wawancara; isi slot di papan lowongan.")
    if action == "approve_invite" and state.get("invite_error"):
        # the provider's error is logged by the pipeline step; HR gets one plain sentence
        raise HTTPException(502, "Sudah disetujui: Siap wawancara, tetapi undangan gagal terkirim (email/WA). Kirim ulang dari kartu.")
    if contacts and state.get("invite_error"):
        raise HTTPException(502, f"{'Form konfirmasi' if action in ('shortlist', 'ask_again') else 'Undangan'} gagal terkirim (email/WA), jadi tidak ada yang berubah. Coba lagi.")


@app.post("/applications/{application_id}/actions")
async def act(application_id: UUID, body: ActionIn, user: User = Depends(current_user)):
    await apply_action(str(application_id), body.action, user)
    return {"application_id": str(application_id), "action": body.action}


class ReplyIn(BaseModel):
    channel: Literal["whatsapp", "email", "web"]  # web: the candidate's /karir chat
    text: str = Field(min_length=1, max_length=2000)


@app.post("/applications/{application_id}/reply")
async def hr_reply(application_id: UUID, body: ReplyIn, _: User = Depends(require_hr)):
    """HR writes to the candidate on the chosen channel; the conversation is then HR's (the agent stays silent)."""
    application = await _application(application_id)
    if application["opted_out_at"]:
        raise HTTPException(409, "Kandidat meminta tidak dihubungi lagi (STOP)")
    app_id, text = str(application_id), body.text.strip()
    try:
        if body.channel == "whatsapp":
            if not notify.can_whatsapp(application):
                raise HTTPException(409, "Kandidat tidak punya nomor WhatsApp, atau WhatsApp belum diatur")
            await whatsapp.send_text(application["phone_e164"], text, app_id, sent_by="hr")
        elif body.channel == "web":
            if not (email.is_valid_address(application.get("email")) and await db.has_karir_login(application["email"])):
                raise HTTPException(409, "Kandidat belum pernah masuk ke chat di halaman karier")
            await db.log_email("out", application["email"], text, app_id, sent_by="hr", via="web")
        else:
            if not email.is_valid_address(application.get("email")):
                raise HTTPException(409, "Kandidat tidak punya alamat email")
            subject = f"Pesan dari tim rekrutmen: {application['job_title']}"
            await email.send_email([application["email"]], subject, text)
            await db.log_email("out", application["email"], text, app_id, subject=subject, sent_by="hr")
    except (whatsapp.WhatsAppError, email.EmailError) as e:
        raise HTTPException(502, f"Pesan tidak terkirim: {e}") from e
    if application["candidate_id"]:  # screening links the candidate; before that there is no conversation to hold
        await db.hr_replied(str(application["candidate_id"]))
    return {"sent": True, "conversation": "hr" if application["candidate_id"] else "agent"}


@app.post("/applications/{application_id}/hand-back")
async def hr_hand_back(application_id: UUID, _: User = Depends(require_hr)):
    """ "Kembalikan ke Agent": the agent answers this candidate again."""
    application = await _application(application_id)
    if application["candidate_id"]:
        await db.hand_back(str(application["candidate_id"]))
        # the candidate's last message still unanswered: the agent answers it now, not only their next one
        last = await db.last_message_of(str(application["candidate_id"]))
        if last and last["direction"] == "in":
            ch = candidate_chat.channel_for(last)
            task = asyncio.create_task(_answer_waiting(ch, last["body"]))
            _background.add(task)
            task.add_done_callback(_background.discard)
    return {"conversation": "agent"}


_background: set[asyncio.Task] = set()  # held so a running answer is not garbage-collected


async def _answer_waiting(ch, text: str) -> None:
    try:
        await candidate_chat.converse(ch, text)
    except Exception as e:
        log.error("Answer after hand-back failed: %s", type(e).__name__)


class NotesIn(BaseModel):
    notes: str = Field(max_length=5000)


@app.put("/applications/{application_id}/interview-notes")
async def put_interview_notes(application_id: UUID, body: NotesIn, _: User = Depends(require_hr)):
    await _application(application_id)
    interview = await db.latest_interview(str(application_id))
    if interview is None:
        raise HTTPException(404, "Belum ada wawancara")
    await db.set_interview(str(interview["id"]), notes=body.notes)
    return {"application_id": str(application_id), "notes": body.notes}


async def notify_rejection(application_id: str, user: User) -> bool:
    """Sends one queued rejection notice; False when the candidate has no email or WhatsApp (closed unsent)."""
    await runner.resume(application_id, "notify", user.id)  # without email or WhatsApp it closes without sending
    return bool((await db.get_application(application_id))["rejection_sent_at"])


@app.post("/jobs/{job_id}/notify-rejections")
async def notify_rejections(job_id: UUID, user: User = Depends(require_hr)):
    sent, unreachable, failed = 0, [], []
    for application_id in await db.applications_in_stage("rejected_pending", str(job_id)):
        try:
            if await notify_rejection(application_id, user):
                sent += 1
            else:
                unreachable.append(application_id)
        except Exception:  # e.g. a Resend error; the thread stays retryable
            log.exception("rejection email failed for application %s", application_id)
            failed.append(application_id)
    return {"sent": sent, "unreachable": unreachable, "failed": failed}


@app.get("/applications/{application_id}/cv-url")
async def cv_url(application_id: UUID, _: User = Depends(current_user)):
    application = await _application(application_id)
    return {"url": await storage.signed_cv_url(application["cv_path"])}


MAX_WEBHOOK_BYTES = 1_048_576


@app.post("/webhooks/calcom")
async def calcom_webhook(request: Request):
    # No auth dependency: the HMAC signature is the auth, so nothing is stored for an unsigned call.
    secret = settings.calcom_webhook_secret
    if not secret:
        raise HTTPException(503, "Webhook secret is not configured")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Body too large")
    chunks, size = [], 0
    async for chunk in request.stream():  # also caps a body that sent no content-length
        size += len(chunk)
        if size > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "Body too large")
        chunks.append(chunk)
    body = b"".join(chunks)
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    given = request.headers.get("x-cal-signature-256", "").strip().lower()
    # bytes: comparing str raises TypeError on non-ASCII header values
    if not hmac.compare_digest(expected.encode(), given.encode("latin-1")):
        raise HTTPException(401, "Bad signature")
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(400, "Body must be a JSON object")
    trigger = payload.get("triggerEvent")
    digest = hashlib.sha256(body).hexdigest()
    event_id = await db.store_calcom_event(digest, trigger if isinstance(trigger, str) else None, payload)
    # A duplicate whose handling never finished is run again; one that has a result is not.
    to_handle = event_id or await db.unhandled_calcom_event(digest)
    if to_handle and not await calcom.apply_event(to_handle, payload):
        raise HTTPException(500, "Could not handle the event")  # Cal.com redelivers on an error
    return {"status": "stored" if to_handle else "duplicate", "event_id": to_handle}


REMINDER_AFTER = timedelta(days=2)
SWEEP_AFTER = timedelta(minutes=5)  # leaves alone an event still being handled or about to be redelivered


def check_cron_secret(request: Request) -> None:
    # No user auth: the scheduler's shared secret is the auth.
    secret = settings.cron_secret
    if not secret:
        raise HTTPException(503, "Cron secret is not configured")
    given = request.headers.get("x-cron-secret", "")
    if not hmac.compare_digest(secret.encode(), given.encode("latin-1")):  # bytes: str raises on non-ASCII
        raise HTTPException(401, "Bad cron secret")


@app.get("/agent/today")
async def agent_today(_: User = Depends(current_user)):
    """The Home section: today's run, three numbers that are always current, and the morning cards. Both roles read it."""
    today = daily.wib_today()
    async with db.pool.connection() as conn:
        run = await (
            await conn.execute("select status, summary, finished_at from agent_runs where run_date = %s", (today,))
        ).fetchone()
    jobs = (await report_data.attention())["jobs"]
    notes = [n for j in jobs for n in report_data.jd_note_lines(await report_data.pass_rates(j["job_id"]))]
    return {
        "run": run,
        "can_rerun": settings.daily_rerun,  # allow re-running the morning routine on the same day
        "insights": {
            "needs_review": sum(j["counts"].get("needs_review", 0) for j in jobs),
            "not_booked": sum(len(j["stuck"]["not_booked"]) for j in jobs),
            "checklist": notes[0] if notes else None,
        },
        "cards": await chat_actions.morning_cards(today),
    }


def _day(date_: str | None):
    from datetime import date as date_cls
    try:
        return date_cls.fromisoformat(date_) if date_ else daily.wib_today()
    except ValueError as e:
        raise HTTPException(422, "Tanggal harus YYYY-MM-DD") from e


@app.get("/agents/status")
async def agents_status(_: User = Depends(current_user)):
    """The two agent cards and the tools row. Numbers from the database, never from AI."""
    return await agents.status(daily.wib_today())


@app.get("/agents/{who}/activity")
async def agents_activity(who: Literal["hr", "kandidat"], date: str | None = None, _: User = Depends(current_user)):
    return {"steps": await agents.steps(who, _day(date))}


_runs: set[asyncio.Task] = set()  # keeps the background run referenced


@app.post("/agent/run-now", status_code=202)
async def agent_run_now(_: User = Depends(require_hr)):
    """W10 "Jalankan kerja pagi sekarang": no cron needed on a participant's laptop. Runs in the background."""
    today = daily.wib_today()
    if not await daily.claim(today, again=True):
        async with db.pool.connection() as conn:
            run = await (await conn.execute("select status, finished_at from agent_runs where run_date = %s", (today,))).fetchone()
        if run and run["status"] == "running":
            raise HTTPException(409, "Cek pagi sedang berjalan.")
        at = run["finished_at"].astimezone(WIB).strftime("%H.%M") if run and run["finished_at"] else ""
        raise HTTPException(409, f"Sudah berjalan hari ini pukul {at} WIB.")
    task = asyncio.create_task(daily.execute(today))
    _runs.add(task)
    task.add_done_callback(_runs.discard)
    return {"status": "started"}


@app.post("/cron/daily-agent")
async def daily_agent(request: Request):
    check_cron_secret(request)
    return await daily.run_daily(daily.wib_today())


@app.post("/cron/daily-email")
async def daily_email_route(request: Request):
    check_cron_secret(request)
    result = await daily_email.send_daily(daily.wib_today())
    if result["status"] == "failed":
        raise HTTPException(502, result["error"])
    return result


@app.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, background: BackgroundTasks):
    """OpenWA's message.received webhook. The candidate's message is stored once by its id and OpenWA gets its 200
    at once; the candidate agent answers after that (OpenWA waits only 10 s, and a reply can wait longer in the send
    queue). Anything signed but unusable (another event or session, a group, our own message, media)
    gets 200 "ignored", so OpenWA doesn't redeliver it forever. So does a sender outside WHATSAPP_ALLOWED_NUMBERS
    (all of them when that list is empty), unless WHATSAPP_ALLOW_ALL_NUMBERS is on."""
    if not settings.whatsapp_webhook_secret:
        raise HTTPException(503, "WhatsApp webhook secret is not configured")
    raw = await request.body()
    if not whatsapp.signed(raw, request.headers.get("X-OpenWA-Signature", "")):
        raise HTTPException(401, "Bad signature")
    try:
        body = json.loads(raw)
    except ValueError:
        return {"status": "ignored"}
    data = body.get("data") if isinstance(body, dict) else None
    if not (isinstance(data, dict) and body.get("event") == "message.received" and whatsapp.configured()):
        return {"status": "ignored"}
    msg_id, text = str(data.get("id") or "")[:200], data.get("body")
    text = text.strip()[:4000] if isinstance(text, str) else ""
    sender = str(data.get("from") or "")
    # CV by chat: a document or photo (OpenWA: hasMedia, or type document/image); the caption, if any, is its text
    has_file = bool(data.get("hasMedia")) or data.get("type") in ("document", "image")
    filename = str(data.get("filename") or (data.get("media") or {}).get("filename") or "").strip()[:200] if has_file else ""
    if has_file and text == filename:
        text = ""  # OpenWA may put the file name in body: it is not the person's words
    if data.get("fromMe") or data.get("isGroup") or not (msg_id and sender and (text or has_file)):
        return {"status": "ignored"}
    if str(body.get("sessionId") or "").lower() != whatsapp.session_id():
        return {"status": "ignored"}
    if not whatsapp.accepts_inbound():  # checked before phone_of: a @lid sender costs an OpenWA lookup
        log.info("WhatsApp message ignored: WHATSAPP_ALLOWED_NUMBERS is empty and WHATSAPP_ALLOW_ALL_NUMBERS is off")
        return {"status": "ignored"}
    phone = await whatsapp.phone_of(sender)  # a failed @lid lookup raises: 5xx, and OpenWA retries
    if not phone:
        return {"status": "ignored"}
    if not whatsapp.accepts_from(phone):
        log.info("WhatsApp message ignored: …%s is not in WHATSAPP_ALLOWED_NUMBERS", phone[-4:])
        return {"status": "ignored"}
    logged = "\n".join(x for x in (f"[Berkas: {filename or 'lampiran'}]" if has_file else "", text) if x)
    if not await db.log_whatsapp("in", phone, logged, None, msg_id):
        return {"status": "duplicate"}
    background.add_task(_answer_later, "WhatsApp", phone, partial(
        _answer_whatsapp, phone, logged, msg_id, str(data.get("chatId") or sender) if has_file else None, filename))
    return {"status": "ok"}


ANSWER_RETRY_WAITS = (5, 10)  # after a webhook's 200 the provider never redelivers, so a failed answer is retried here


async def _answer_later(channel: str, who: str, answer) -> None:
    """Runs one inbound message's answer after the webhook's 200, trying again twice when it fails.
    shortcut: an answer still running when the API restarts (a deploy) is lost; the message stays in the
    conversation for HR. Upgrade to a stored job queue if that matters."""
    for attempt, wait in enumerate((0, *ANSWER_RETRY_WAITS)):
        if wait:
            await asyncio.sleep(wait)
        try:
            await answer()
            return
        except Exception:
            log.exception("%s answer failed (attempt %d of %d) for …%s", channel, attempt + 1,
                          len(ANSWER_RETRY_WAITS) + 1, who[-4:])


async def _answer_whatsapp(phone: str, logged: str, msg_id: str, file_chat: str | None, filename: str) -> None:
    """Keeps a sent CV, then lets the candidate agent answer."""
    problem = None
    if file_chat and not await db.opted_out(phone):  # after STOP no CV is kept: nobody may answer them
        problem = await keep_chat_cv("whatsapp", phone, await whatsapp.download_media(file_chat, msg_id, MAX_CV_BYTES),
                                     filename, msg_id)
    await candidate_chat.handle(phone, logged, msg_id, problem)


@app.get("/channels/status")
async def channel_status(_: User = Depends(current_user)):
    """WhatsApp and email: the last hourly check (or one now, if none was stored yet)."""
    return await db.get_setting(channels.KEY) or await channels.refresh()


@app.post("/channels/check")
async def channel_check(_: User = Depends(require_hr)):
    return await channels.refresh()


@app.get("/inbox/unmatched")
async def inbox_unmatched(page: int = Query(1, ge=1), per_page: int = Query(10, ge=1, le=100), _: User = Depends(current_user)):
    """Messages from numbers or addresses that belong to no candidate, one row per sender, latest first ("Pesan belum
    dikenali"): Beranda shows the first 10, its own page all of them."""
    rows, total = await db.unmatched_senders(page, per_page)
    return {"senders": [{**r, "last_at": r["last_at"].isoformat()} for r in rows], "total": total, "page": page, "per_page": per_page}


class SenderIn(BaseModel):
    sender: str = Field(min_length=1, max_length=320)


@app.post("/inbox/unmatched/{channel}/sender/handled")
async def inbox_sender_handled(channel: Literal["whatsapp", "email"], body: SenderIn, _: User = Depends(require_hr)):
    n = await db.mark_sender_handled(channel, body.sender.strip())
    if not n:
        raise HTTPException(404, "Tidak ada pesan dari pengirim ini")
    return {"channel": channel, "sender": body.sender.strip(), "handled": n}


@app.post("/inbox/unmatched/{channel}/{message_id}/handled")
async def inbox_handled(channel: Literal["whatsapp", "email"], message_id: int, _: User = Depends(require_hr)):
    if not await db.mark_handled(channel, message_id):
        raise HTTPException(404, "Pesan tidak ditemukan")
    return {"channel": channel, "id": message_id, "handled": True}


class InboxSettings(BaseModel):
    reply: bool


@app.get("/settings/inbox")
async def get_inbox_settings(_: User = Depends(require_hr)):
    return {"reply": ((await db.get_setting(candidate_chat.UNKNOWN_KEY)) or {}).get("reply", True)}


@app.put("/settings/inbox")
async def put_inbox_settings(body: InboxSettings, user: User = Depends(require_hr)):
    await db.set_setting(candidate_chat.UNKNOWN_KEY, {"reply": body.reply}, user.id)
    return {"reply": body.reply}


class CompanyIn(BaseModel):
    name: str = Field("", max_length=80)
    logo: str | None = Field(None, max_length=500_000)  # a data URL; omitted = keep the saved one
    clear_logo: bool = False


async def _company_view() -> dict:
    saved = await db.get_setting(company.KEY) or {}
    logo = f"data:{saved['logo_type']};base64,{saved['logo']}" if saved.get("logo") else None
    return {"name": saved.get("name") or "", "effective_name": settings.company_name, "logo": logo}


@app.get("/settings/company")
async def get_company(_: User = Depends(require_hr)):
    return await _company_view()


@app.put("/settings/company")
async def put_company(body: CompanyIn, user: User = Depends(require_hr)):
    """Company name and logo for /karir, emails and WhatsApp. An empty name falls back to COMPANY_NAME."""
    saved = await db.get_setting(company.KEY) or {}
    new = {"name": body.name.strip()}
    if body.logo:
        try:
            data, kind = company.parse_logo(body.logo)
        except company.LogoError as e:
            raise HTTPException(422, str(e)) from e
        new |= {"logo": base64.b64encode(data).decode(), "logo_type": kind}
    elif saved.get("logo") and not body.clear_logo:
        new |= {"logo": saved["logo"], "logo_type": saved["logo_type"]}
    await db.set_setting(company.KEY, new, user.id)
    company.apply(new)
    return await _company_view()


@app.post("/webhooks/email")
async def email_webhook(request: Request, background: BackgroundTasks):
    """A candidate's email reply, forwarded by the Cloudflare Email Worker; answered by the same candidate agent as
    WhatsApp, by email. Anything signed but unusable gets 200 "ignored" so the Worker doesn't retry it."""
    if not settings.email_webhook_secret:
        raise HTTPException(503, "Email webhook secret is not configured")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > inbound_email.MAX_WEBHOOK_BODY:
        raise HTTPException(413, "Body too large")
    raw = await request.body()
    if len(raw) > inbound_email.MAX_WEBHOOK_BODY:
        raise HTTPException(413, "Body too large")
    if not inbound_email.signed(raw, request.headers.get("X-Email-Signature", "")):
        raise HTTPException(401, "Bad signature")
    try:
        body = json.loads(raw)
    except ValueError:
        return {"status": "ignored"}
    mail = (inbound_email.parse(body.get("raw"), body.get("too_big") is True)
            if isinstance(body, dict) and isinstance(body.get("raw"), str) else None)
    return await _answer_email(mail, background)


@app.post("/webhooks/resend")
async def resend_inbound_webhook(request: Request, background: BackgroundTasks):
    """A candidate's email reply received by Resend Inbound (email.received, Svix-signed), answered like
    /webhooks/email. The email itself is fetched from Resend's API; an error there is a 500, so Resend retries."""
    if not (settings.resend_webhook_secret and settings.resend_api_key):
        raise HTTPException(503, "Resend inbound is not configured")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Body too large")
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:  # metadata only: the email itself is never in the webhook
        raise HTTPException(413, "Body too large")
    h = request.headers
    try:
        event = resend.Webhooks.verify({"payload": raw.decode(), "webhook_secret": settings.resend_webhook_secret, "headers": {
            "id": h.get("svix-id", ""), "timestamp": h.get("svix-timestamp", ""), "signature": h.get("svix-signature", "")}})
    except ValueError:
        raise HTTPException(401, "Bad signature")
    email_id = (event.get("data") or {}).get("email_id") if event.get("type") == "email.received" else None
    if not email_id or not isinstance(email_id, str):
        return {"status": "ignored"}
    return await _answer_email(await inbound_email.from_resend(email_id), background)


async def _answer_email(mail: dict | None, background: BackgroundTasks) -> dict:
    """The candidate agent's part of an email reply, whichever service received it. The email is stored first and
    the service gets its 200 at once; the agent answers after that."""
    if not mail or not mail["message_id"] or not email.is_valid_address(mail["sender"]):
        return {"status": "ignored"}
    attached = mail.get("cv") or mail.get("cv_problem")
    if mail["auto"] or inbound_email.ours(mail["sender"]) or not (mail["text"] or attached):
        return {"status": "ignored"}
    cv = mail.get("cv")
    note = f"[Berkas: {cv['filename']}]" if cv else "[Berkas terlalu besar atau bukan CV]" if mail.get("cv_problem") else ""
    logged = "\n".join(x for x in (note, mail["text"]) if x)
    if not await db.log_email("in", mail["sender"], logged, None, mail["message_id"], mail["subject"], mail["verified"]):
        return {"status": "duplicate"}
    if not mail["verified"]:  # shown to HR in "Pesan tanpa lamaran"; the agent neither acts on it nor reads it
        log.warning("email reply without a verified sender stored for HR, not answered")
        return {"status": "unverified"}
    background.add_task(_answer_later, "Email", mail["sender"], partial(_answer_mail, mail, logged))
    return {"status": "ok"}


async def _answer_mail(mail: dict, logged: str) -> None:
    """Keeps an attached CV, then lets the candidate agent answer by email."""
    cv, problem = mail.get("cv"), mail.get("cv_problem")
    if cv and not await db.email_opted_out(mail["sender"]):
        problem = await keep_chat_cv("email", mail["sender"], cv["data"], cv["filename"], mail["message_id"])
    await candidate_chat.handle_email(mail["sender"], mail["subject"], logged, mail["message_id"], problem)


@app.post("/cron/reminders")
async def send_reminders(request: Request):
    check_cron_secret(request)
    # Before the reminders, so a booking whose webhook failed is handled first. apply_event logs each failure.
    for event_id, event in await db.stale_calcom_events(SWEEP_AFTER):
        await calcom.apply_event(event_id, event)
    try:  # WhatsApp and email working? Beranda warns, HR is emailed once when one breaks
        await channels.refresh()
    except Exception as e:
        log.error("Channel check failed: %s", type(e).__name__)
    try:  # housekeeping must never cost this hour's reminders
        await db.purge_unmatched()  # messages from people with no application go after 30 days
        await chat_apply.purge()  # CVs sent by chat that no application used go after 7 days
        await karir_chat.purge_expired()  # /karir logins and codes past their expiry
    except Exception as e:
        log.error("Purge of unmatched messages failed: %s", type(e).__name__)
    try:  # A: bookings whose webhook never reached us at all, straight from Cal.com
        await calcom_api.check_now()
    except Exception as e:
        log.warning("Cal.com reconciliation skipped: %s", type(e).__name__)
    sent, failed = 0, []
    in_hours = datetime.now(timezone.utc).astimezone(WIB).hour in SEND_HOURS  # the agent starts nothing at night
    for application_id in await db.due_invite_reminders(REMINDER_AFTER) if in_hours else []:
        app_row = await db.get_application(application_id)
        # re-check: the candidate may have booked (or the row gone) since the due query, and sends are sequential
        if app_row is None or app_row["stage"] != "interview_invited":
            continue
        latest = await db.latest_interview(application_id)
        if latest and latest["status"] == "booked":  # booked; the stage move (e.g. from the sweep) is still running
            continue
        to, base = app_row["email"], app_row["interview_link"]
        if not notify.reachable(app_row):
            continue
        try:  # B: never remind someone who booked while their webhook was lost
            if base and await calcom_api.booked_already(application_id, to):
                continue
        except Exception as e:
            log.warning("Cal.com check before a reminder failed, reminding anyway: %s", type(e).__name__)
        if not await db.claim_reminder(application_id, "interview_invited"):
            continue
        try:
            # the greeting falls back to "Halo," rather than greeting a file name
            real_name = calcom.real_name(app_row)
            link = calcom.booking_link(base, application_id, real_name, to) if base else None
            slots = await db.free_slots(str(app_row["job_id"]))
            if not slots:  # nothing left to pick: HR sees "Isi slot wawancara" on Beranda
                continue
            if error := await notify.reach(
                app_row, lambda: email.send_interview_reminder(to, real_name, app_row["job_title"], slots, link),
                notify.invite_reminder_text(real_name, app_row["job_title"], slots, link),
            ):
                raise RuntimeError(error)
            sent += 1
        except Exception as e:
            log.error("Reminder for %s failed: %s", application_id, type(e).__name__)
            await db.release_reminder(application_id, "interview_invited")
            failed.append(application_id)
    confirm_sent, no_response = await _confirmation_follow_ups(failed)
    try:  # conversations HR took over: notify, fall back after 12 hours, hand back after 3 quiet days
        await hr_conversations(in_hours)
    except Exception as e:
        log.error("HR conversation upkeep failed: %s", type(e).__name__)
    return {"sent": sent + confirm_sent, "no_response": no_response, "failed": failed}


async def hr_conversations(in_hours: bool) -> None:
    """The hourly part of HR taking a conversation over (20261209000029)."""
    await db.hand_back_idle()
    if handed := await db.hr_to_notify():  # one email per hour at most, listing each conversation once
        lines = "\n".join(f"- {h['name']}: {settings.web_origin}/applications/{h['application_id']}/percakapan" for h in handed)
        await email.send_staff_email(f"Perlu dibalas HR: {len(handed)} percakapan kandidat",
                                     f"Agent HR menyerahkan percakapan ini ke tim HR:\n\n{lines}")
    if not in_hours:  # the agent starts nothing at night; the 12-hour answer waits until 08.00 WIB
        return
    for due in await db.hr_fallbacks_due():
        ch = candidate_chat.channel_for(due)
        await db.agent_answered_for_hr(due["id"])  # first: a failing answer is not retried every hour
        try:
            await candidate_chat.converse(ch, due["body"], None, hr_fallback=True)
        except Exception as e:
            log.error("Agent answer while HR holds %s failed: %s", due["id"], type(e).__name__)


SEND_HOURS = confirm_token.SEND_HOURS


async def _confirmation_follow_ups(failed: list[str]) -> tuple[int, int]:
    """Day 2: one reminder with a fresh link (in sending hours). Day 4: HR sees "tidak membalas"."""
    now = datetime.now(timezone.utc)
    sent = no_response = 0
    if now.astimezone(WIB).hour in SEND_HOURS:  # automatic requests held back overnight
        for app_id in await db.queued_confirmations():
            if not await db.claim_queued_confirmation(app_id):  # HR resent or acted meanwhile
                continue
            app_row = await db.get_application(app_id)
            token, hashed, expires = confirm_token.new_token()
            name, link = calcom.real_name(app_row), confirm_token.link(token)
            try:
                if error := await notify.reach(
                    app_row,
                    lambda: email.send_confirmation_request(
                        app_row["email"], name, app_row["job_title"], app_row["location"], link, settings.confirm_link_days
                    ),
                    notify.confirm_text(name, settings.company_name.strip(), app_row["job_title"], app_row["location"], link),
                ):
                    raise RuntimeError(error)
                await db.mark_queued_sent(app_id, hashed, expires)
                await db.set_contact_state(app_id, "sent")
                sent += 1
            except Exception as e:  # HR sees "Tidak bisa dihubungi" and can fix the address and resend
                log.error("Queued confirmation for %s failed: %s", app_id, type(e).__name__)
                await db.set_contact_state(app_id, "unreachable")
                failed.append(app_id)
    for row in await db.confirmations_waiting():
        app_id, age = row["application_id"], now - row["sent_at"]
        try:
            if age >= timedelta(days=settings.confirm_no_response_days):
                if row["contact_state"] != "no_response":
                    try:
                        await runner.resume(app_id, "no_response", None)
                        no_response += 1
                    except runner.ActionNotAllowed:  # HR acted meanwhile
                        pass
                continue
            if age < timedelta(days=settings.confirm_reminder_days) or now.astimezone(WIB).hour not in SEND_HOURS:
                continue
            app_row = await db.get_application(app_id)
            if app_row is None or not notify.reachable(app_row) or not await db.claim_reminder(app_id, "confirming"):
                continue
        except Exception as e:  # one bad row must not stop the others
            log.error("Confirmation follow-up for %s failed: %s", app_id, type(e).__name__)
            failed.append(app_id)
            continue
        token, hashed, expires = confirm_token.new_token()
        name, link = calcom.real_name(app_row), confirm_token.link(token)
        try:  # the old link keeps working until the new one is in the candidate's inbox
            if error := await notify.reach(
                app_row,
                lambda: email.send_confirmation_reminder(app_row["email"], name, app_row["job_title"], app_row["location"], link),
                notify.confirm_reminder_text(name, app_row["job_title"], link),
            ):
                raise RuntimeError(error)
            await db.rotate_confirmation_token(app_id, hashed, expires)
            sent += 1
        except Exception as e:
            log.error("Confirmation reminder for %s failed: %s", app_id, type(e).__name__)
            await db.release_reminder(app_id, "confirming")
            failed.append(app_id)
    return sent, no_response
