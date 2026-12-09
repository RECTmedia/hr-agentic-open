"""Preview cards: an action tool only saves one, and the work runs when its owner presses Confirm
(or any HR user, for a morning card)."""
import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date
from functools import partial
from typing import TYPE_CHECKING

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from app import db, storage
from app.auth import User
from app.config import settings
from app.chat import queries
from app.pipeline import runner

if TYPE_CHECKING:
    from app.chat.agent import ChatContext  # agent imports the tools, which import this module

log = logging.getLogger(__name__)

_CARD = "id::text as id, kind, summary, payload->'items' as items, payload->'examples' as examples, status, result"
POLL_EVERY = 0.5  # seconds between looks at a card another confirm is running
POLL_FOR = 30  # seconds; after that the card is returned still "running"
# A chat card is its session owner's; a morning card (agent_run_date set, created_by null) is any HR user's.
_ACCESS = "(created_by = %s or agent_run_date is not null)"


# Cards of which a chat needs one at a time: a new one replaces the pending one about the same thing (6 Dec 2026), so
# "tambahkan lagi …" before Confirm gives HR the corrected card instead of two. None: the kind alone is the subject;
# "item": the first item's id (the job, the candidate). Kinds made in sets (reject groups, …) are never replaced.
REPLACEABLE = {
    "draft_job": None, "auto_recruit": None, "app_settings": None,
    "job_settings": "item", "edit_checklist": "item", "job_status": "item", "add_slots": "job",
    "send_message": "item", "interview_result": "item", "cancel_interview": "item", "link_contact": "item", "add_contact": "item",
}


async def create_card(ctx: "ChatContext", kind: str, summary: str, payload: dict, items: list[dict]) -> dict:
    if ctx.session_id and kind in REPLACEABLE:
        how = REPLACEABLE[kind]
        subject = payload.get("job_id") if how == "job" else (items[0]["id"] if how == "item" and items else None)
        async with db.pool.connection() as conn:
            await conn.execute(
                "update pending_actions set status = 'cancelled', decided_at = now(), result = %s where session_id = %s "
                "and kind = %s and status = 'pending' and (%s::text is null or coalesce(payload->>'job_id', "
                "payload->'items'->0->>'id') = %s)",
                (Jsonb({"error": "Diganti kartu baru di bawah"}), ctx.session_id, kind, subject, subject))
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "insert into pending_actions (session_id, created_by, agent_run_date, kind, summary, payload) "
            f"values (%s, %s, %s, %s, %s, %s) returning {_CARD}",
            (ctx.session_id, ctx.user_id, ctx.agent_run_date, kind, summary, Jsonb({**payload, "items": items})),
        )
        return await cur.fetchone()


async def morning_cards(run_date: date) -> list[dict]:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            f"select {_CARD} from pending_actions where agent_run_date = %s order by created_at desc", (run_date,)
        )
        return await cur.fetchall()


async def get_card(card_id: str, user_id: str) -> dict | None:
    # created_by is the session's owner (or any HR user, for a morning card): the tool saves the card with the user
    # of the session it runs in
    async with db.pool.connection() as conn:
        cur = await conn.execute(f"select {_CARD} from pending_actions where id = %s and {_ACCESS}", (card_id, user_id))
        return await cur.fetchone()


async def _owned(card_id: str, user_id: str) -> dict:
    card = await get_card(card_id, user_id)
    if card is None:
        raise HTTPException(404, "Kartu tidak ditemukan")
    return card


async def confirm(card_id: str, user: User, excluded: list[str] | None = None) -> dict:
    """`excluded`: item ids HR took out of the card before confirming; they are skipped and listed as such."""
    async with db.pool.connection() as conn:
        cur = await conn.execute(  # the flip is the guard: a second click or tab finds no pending row
            f"update pending_actions set status = 'running' where id = %s and {_ACCESS} and status = 'pending' "
            "returning kind, payload",
            (card_id, user.id),
        )
        row = await cur.fetchone()
    if row is None:
        card = await _owned(card_id, user.id)
        # A confirm from another tab is running it: wait for its outcome, so this tab gets the final status too.
        for _ in range(int(POLL_FOR / POLL_EVERY)):
            if card["status"] != "running":
                break
            await asyncio.sleep(POLL_EVERY)
            card = await _owned(card_id, user.id)
        return card
    payload, out = row["payload"], set(excluded or []) if row["kind"] == "reject" else set()  # only reject cards let HR take items out
    kept = [i for i in payload["items"] if i["id"] not in out]
    try:
        result, status = await EXECUTORS[row["kind"]]({**payload, "items": kept}, user), "done"
        if taken := [{**i, "reason": "Dikeluarkan oleh HR"} for i in payload["items"] if i["id"] in out]:
            result["skipped"] = taken + result.get("skipped", [])
    except Exception as e:
        log.error("Card %s failed: %s", card_id, type(e).__name__)  # the type only: the message can hold candidate data
        result, status = {"error": e.detail if isinstance(e, HTTPException) else "Terjadi kesalahan"}, "failed"
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            f"update pending_actions set status = %s, result = %s, decided_at = now() where id = %s returning {_CARD}",
            (status, Jsonb(result), card_id),
        )
        return await cur.fetchone()


async def cancel(card_id: str, user: User) -> dict:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "update pending_actions set status = 'cancelled', decided_at = now() "
            f"where id = %s and {_ACCESS} and status = 'pending' returning {_CARD}",
            (card_id, user.id),
        )
        row = await cur.fetchone()
    return row or await _owned(card_id, user.id)


async def fail_running_cards() -> None:
    """At startup, like runner.recover_stuck: one uvicorn worker, so a card still running was orphaned by the restart."""
    async with db.pool.connection() as conn:
        await conn.execute(
            "update pending_actions set status = 'failed', result = %s, decided_at = now() where status = 'running'",
            (Jsonb({"error": "Terhenti karena server dimulai ulang. Cek papan lowongan sebelum mencoba lagi."}),),
        )


async def _run_items(items: list[dict], work: Callable[[dict], Awaitable[str | None]]) -> dict:
    """`work` returns why it skipped an item, or None when it did it. An item that moved since the preview (an
    HTTPException) is skipped with its reason, and any other error with a generic one: the rest still run."""
    done, skipped = [], []
    for item in items:
        try:
            reason = await work(item)
        except HTTPException as e:
            reason = e.detail
        except Exception as e:
            log.error("Card item failed: %s", type(e).__name__)  # the type only: the message can hold candidate data
            reason = "Terjadi kesalahan"
        if reason:
            skipped.append({**item, "reason": reason})
        else:
            done.append(item["id"])
    return {"done": done, "skipped": skipped}


async def _each(action: str, payload: dict, user: User) -> dict:
    from app.main import apply_action  # main includes the chat router, so import it late

    async def work(item: dict) -> None:
        await apply_action(item["id"], action, user)
    return await _run_items(payload["items"], work)


async def _draft_job(payload: dict, user: User) -> dict:
    from app.main import create_job_from_text  # main includes the chat router, so import it late

    job = await create_job_from_text(payload["title"], payload["kualifikasi"], payload["persona"], user)
    return {"done": [job["id"]], "skipped": [], "link": f"/jobs/new?id={job['id']}"}


async def _add_to_job(payload: dict, user: User) -> dict:
    job_id = payload["job_id"]
    job = await queries.job(job_id)
    apps: dict[str, str] = {}  # candidate id -> the new application, so the done card links to it

    async def work(item: dict) -> str | None:
        if job is None or job["status"] != "open":
            return "Lowongan tidak sedang dibuka"
        if await queries.has_applied(job_id, item["id"]):
            return "Sudah melamar di lowongan ini"
        cv = (await queries.past_candidates([item["id"]]))[item["id"]]
        path = f"{job_id}/{uuid.uuid4().hex}"
        await storage.upload_cv(path, await storage.download_cv(cv["cv_path"]), cv["cv_mime"])
        application_id = await db.create_application(job_id, path, cv["cv_filename"], cv["cv_mime"])
        await db.set_candidate(application_id, item["id"])  # before screening, so the result lands on this candidate
        runner.start_screening(application_id)
        apps[item["id"]] = application_id
    return {**await _run_items(payload["items"], work), "apps": apps}


async def _upload_cvs(payload: dict, user: User) -> dict:
    from app.main import detect_cv_mime  # main includes the chat router, so import it late

    job_id = payload["job_id"]
    job = await queries.job(job_id)

    async def work(item: dict) -> str | None:
        if job is None or job["status"] != "open":
            return "Lowongan tidak sedang dibuka"
        data = await storage.download_cv(item["id"])
        mime = detect_cv_mime(data)
        if mime is None:
            return "Bukan PDF atau gambar"
        # A copy, as the board's upload stores it: two cards over one staged file must not share a cv_path.
        # shortcut: chat/ holds staging only and nothing deletes it; add a retention job that deletes by prefix.
        path = f"{job_id}/{uuid.uuid4().hex}"
        await storage.upload_cv(path, data, mime)
        runner.start_screening(await db.create_application(job_id, path, item["label"], mime))
    return await _run_items(payload["items"], work)


async def _reject(payload: dict, user: User) -> dict:
    """Rejects only candidates still waiting for review in lane belum_memenuhi: anyone who moved since the card
    was made (screened again, reviewed on the board) is skipped and reported."""
    from app.main import apply_action

    still = {r["application_id"] for r in await queries.failing_must(application_ids=[i["id"] for i in payload["items"]])}

    async def work(item: dict) -> str | None:
        if item["id"] not in still:
            return "Sudah tidak lagi menunggu tinjauan dengan syarat wajib yang gagal"
        await apply_action(item["id"], "reject", user)
    return await _run_items(payload["items"], work)


def _cv_pdf(cv: dict) -> bytes:
    """The portal's plain-text CV as a simple PDF, so it is screened like any CV a candidate would send."""
    from html import escape

    from app.reports.render import html_to_pdf

    body = escape(cv.get("cv_text") or "")
    return html_to_pdf(f"<html><body style='font-family:sans-serif;font-size:11pt;white-space:pre-wrap'>{body}</body></html>")


async def _portal_import(payload: dict, user: User) -> dict:
    from app.main import store_cv_application  # main includes the chat router, so import it late

    job_id = payload["job_id"]
    job = await queries.job(job_id)
    phone_for = payload.get("my_whatsapp_for")

    async def work(item: dict) -> str | None:
        if job is None or job["status"] != "open":
            return "Lowongan tidak sedang dibuka"
        cv = payload["cvs"].get(item["id"]) or {}
        if not cv.get("cv_text"):
            return "CV kosong di portal"
        data = await asyncio.to_thread(_cv_pdf, cv)
        override = {k: cv[k] for k in ("name", "email") if cv.get(k)}
        if item["id"] == phone_for and settings.test_wa_number:
            override["phone"] = settings.test_wa_number
        _, status = await store_cv_application(job, data, "application/pdf", f"{item['id']}.pdf", "portal",
                                               f"mcp-cv:{job_id}:{item['id']}", override)
        return "Sudah ada di lowongan ini" if status == "duplicate" else None
    return await _run_items(payload["items"], work)


async def _auto_recruit(payload: dict, user: User) -> dict:
    """Decision 5 Dec 2026: one card creates the job with the checklist HR saw, opens it and pulls the portal CVs;
    screening, contacting and approving then run on the automatic path."""
    from app import calcom_api
    from app.ai.schemas import Checklist
    from app.main import JobDetailsIn, create_job_from_text

    checklist = Checklist.model_validate(payload["checklist"])
    if checklist.seniority is None:  # nobody set the scoring on this path: "mid" keeps the score gate on (6 Dec 2026)
        checklist.seniority = "mid"
    job = await create_job_from_text(payload["title"], payload["kualifikasi"], payload["persona"], user,
                                     JobDetailsIn(**payload["details"]), checklist)
    await db.lock_job(job["id"])
    await calcom_api.ensure_interview_link(job["id"])
    result = await _portal_import({"job_id": job["id"], "items": payload["cv_items"], "cvs": payload["cvs"]}, user)
    return {**result, "link": f"/jobs/{job['id']}"}


async def _approve(payload: dict, user: User) -> dict:
    return await _each("approve_invite", payload, user)  # approving always invites (5 Dec 2026), old cards too


async def _notify_rejections(payload: dict, user: User) -> dict:
    from app.main import notify_rejection

    async def work(item: dict) -> str | None:
        if (await db.get_application(item["id"]) or {}).get("stage") != "rejected_pending":
            return "Sudah tidak menunggu kabar penolakan"
        return None if await notify_rejection(item["id"], user) else "Tidak ada email atau nomor WhatsApp; ditutup tanpa kabar"
    return await _run_items(payload["items"], work)


async def _job_settings(payload: dict, user: User) -> dict:
    from app.main import JobDetailsIn

    changes = payload["changes"]

    async def work(item: dict) -> str | None:
        job = await db.get_job(item["id"])
        if job is None:
            return "Lowongan tidak ditemukan"
        if job["status"] == "closed":
            return "Lowongan sudah ditutup"
        fields = ("salary_min", "salary_max", "show_salary", "location", "work_schedule")
        try:  # the job may have changed since the card was made: check the result as the board's form does
            details = JobDetailsIn(**{**{k: job[k] for k in fields}, **{k: changes[k] for k in fields if k in changes}})
        except ValidationError:
            return "Gaji terendah di atas gaji tertinggi; tidak ada yang diubah"
        if any(k in changes for k in fields):
            await db.set_job_details(item["id"], details.model_dump())
        if "interview_link" in changes:
            await db.set_interview_link(item["id"], changes["interview_link"])
        if "auto_contact" in changes or "auto_level" in changes:
            await db.set_auto_advance(item["id"], changes.get("auto_contact", job["auto_advance"]), changes.get("auto_level"))
        return None
    return await _run_items(payload["items"], work)


async def _job_status(payload: dict, user: User) -> dict:
    async def work(item: dict) -> str | None:
        job = await db.get_job(item["id"])
        if payload["status"] == "open":
            if job is None or job["status"] != "draft":
                return "Bukan draf lagi"
            await db.lock_job(item["id"])
            from app import calcom_api
            await calcom_api.ensure_interview_link(item["id"])
        elif n := await db.in_progress_count(item["id"]):
            return f"Masih ada {n} kandidat yang sedang diproses"
        elif not await db.close_job(item["id"]):
            return "Lowongan tidak sedang dibuka"
        return None
    result = await _run_items(payload["items"], work)
    if payload["status"] == "open" and result["done"]:
        result["link"] = f"/jobs/{result['done'][0]}"
    return result


async def _edit_checklist(payload: dict, user: User) -> dict:
    from app.ai.schemas import Checklist

    async def work(item: dict) -> str | None:
        job = await db.get_job(item["id"])
        if job is None or job["status"] != "draft":
            return "Bukan draf lagi: checklist sudah dikunci"
        if job["checklist_version"] != payload["version"]:  # HR edited it on the page since the card was made
            return "Checklist sudah berubah sejak kartu dibuat; minta Agent HR menyiapkan ulang"
        await db.update_checklist(item["id"], Checklist.model_validate(payload["checklist"]))
        return None
    result = await _run_items(payload["items"], work)
    if result["done"]:
        result["link"] = f"/jobs/new?id={result['done'][0]}"
    return result


async def _add_contact(payload: dict, user: User) -> dict:
    async def work(item: dict) -> str | None:
        if payload.get("email"):
            await db.set_candidate_email(item["id"], payload["email"])
        if payload.get("phone"):
            await db.set_candidate_phone(item["id"], payload.get("phone_raw") or payload["phone"], payload["phone"])
        return None
    return await _run_items(payload["items"], work)


async def _add_slots(payload: dict, user: User) -> dict:
    """As the board's "Tambah slot": each slot, then the approved candidates whose invite waited for one are invited."""
    from datetime import datetime, timedelta, timezone

    job_id = payload["job_id"]

    async def work(item: dict) -> str | None:
        job = await db.get_job(job_id)
        if job is None or job["status"] == "closed":
            return "Lowongan sudah ditutup"
        iso, minutes = item["id"].rsplit("|", 1)
        start = datetime.fromisoformat(iso)
        if start <= datetime.now(timezone.utc):
            return "Waktunya sudah lewat"
        return None if await db.add_slot(job_id, start, start + timedelta(minutes=int(minutes))) else "Sudah ada slot pada jam itu"
    result = await _run_items(payload["items"], work)
    if result["done"]:
        from app import calcom_api
        calcom_api.sync_later(job_id)
        for app_id in await db.shortlisted_waiting(job_id):  # in the background, as the board does
            runner.resume_later(app_id, "invite", user.id)
        result["link"] = f"/jobs/{job_id}"
    return result


async def _cancel_interview(payload: dict, user: User) -> dict:
    """Cancels a slot-booked interview and frees its slot; reschedule sends the job's free slots again (the board's
    "Kirim ulang" after a cancellation)."""
    from app.main import apply_action

    async def work(item: dict) -> str | None:
        latest = await db.latest_interview(item["id"])
        if latest is None or str(latest["id"]) != payload["interview_id"] or latest["status"] != "booked":
            return "Wawancara ini sudah berubah sejak kartu dibuat"
        async with db.pool.connection() as conn, conn.transaction():
            await conn.execute("update interviews set status = 'cancelled', updated_at = now() where id = %s", (latest["id"],))
            await conn.execute("update interview_slots set application_id = null where id::text = %s and application_id = %s",
                               (latest["calcom_uid"].removeprefix("slot-"), item["id"]))
        from app import calcom_api
        calcom_api.sync_later(str((await db.get_application(item["id"]))["job_id"]))  # the freed slot opens again
        if payload["reschedule"]:
            try:
                await apply_action(item["id"], "resend", user)
            except HTTPException as e:
                return f"Wawancara dibatalkan, tetapi jadwal baru belum terkirim: {e.detail}"
        return None
    return await _run_items(payload["items"], work)


async def _send_message(payload: dict, user: User) -> dict:
    """HR's message as written on the card, by every channel the candidate has. Email is logged like WhatsApp, so both
    show in the candidate's conversation."""
    from app import email, notify

    async def work(item: dict) -> str | None:
        app = await db.get_application(item["id"])
        subject = f"Pesan dari tim rekrutmen: {app['job_title']}"

        async def mail() -> None:
            await email.send_email([app["email"]], subject, payload["text"])
            await db.log_email("out", app["email"], payload["text"], item["id"], subject=subject, sent_by="hr")
        channel = payload.get("channel")  # None: every channel the candidate has
        # HR's words, but the agent keeps the conversation: it answers the reply (only HR's own replies on the
        # Percakapan page take a conversation over)
        return await notify.reach(app, mail if channel != "whatsapp" else None, payload["text"] if channel != "email" else None,
                                  sent_by="hr")
    return await _run_items(payload["items"], work)


async def _interview_result(payload: dict, user: User) -> dict:
    """HR's notes are added under the interview's notes (never replacing them); offer and reject run as the board's buttons."""
    from app.main import apply_action

    async def work(item: dict) -> str | None:
        latest = await db.latest_interview(item["id"])
        if latest is None or str(latest["id"]) != payload["interview_id"]:
            return "Wawancara ini sudah berubah sejak kartu dibuat"
        if payload["notes"]:
            old = (latest["notes"] or "").strip()
            await db.set_interview(str(latest["id"]), notes=f"{old}\n\n{payload['notes']}" if old else payload["notes"])
        if payload["result"] != "notes_only":
            await apply_action(item["id"], payload["result"], user)
        return None
    return await _run_items(payload["items"], work)


async def _link_contact(payload: dict, user: User) -> dict:
    async def work(item: dict) -> str | None:
        if payload.get("email"):
            await db.set_candidate_email(item["id"], payload["email"])
        if payload.get("phone"):
            await db.set_candidate_phone(item["id"], payload["phone"], payload["phone"])
        await db.mark_sender_handled(payload["channel"], payload["sender"])
        return None
    return await _run_items(payload["items"], work)


async def _app_settings(payload: dict, user: User) -> dict:
    """As Pengaturan's forms save them: the company name keeps the saved logo; auto-reply is the inbox switch."""
    from app import candidate_chat, company

    changes = payload["changes"]

    async def work(item: dict) -> str | None:
        if "company_name" in changes:
            saved = await db.get_setting(company.KEY) or {}
            new = {"name": changes["company_name"], **{k: saved[k] for k in ("logo", "logo_type") if saved.get(k)}}
            await db.set_setting(company.KEY, new, user.id)
            company.apply(new)
        if "auto_reply_unknown" in changes:
            await db.set_setting(candidate_chat.UNKNOWN_KEY, {"reply": changes["auto_reply_unknown"]}, user.id)
        return None
    return await _run_items(payload["items"], work)


EXECUTORS: dict[str, Callable[[dict, User], Awaitable[dict]]] = {
    "app_settings": _app_settings,
    "add_slots": _add_slots,
    "cancel_interview": _cancel_interview,
    "send_message": _send_message,
    "interview_result": _interview_result,
    "link_contact": _link_contact,
    "reject_selected": partial(_each, "reject"),
    "request_confirmation": partial(_each, "shortlist"),
    "approve": _approve,
    "notify_rejections": _notify_rejections,
    "job_settings": _job_settings,
    "job_status": _job_status,
    "add_contact": _add_contact,
    "edit_checklist": _edit_checklist,
    "portal_import": _portal_import,
    "auto_recruit": _auto_recruit,
    "reject": _reject,
    "resend_invite": partial(_each, "resend"),
    "resend_confirmation": partial(_each, "resend"),
    "draft_job": _draft_job,
    "add_to_job": _add_to_job,
    "upload_cvs": _upload_cvs,
}
