from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from app import email
from app import phone as phone_mod
from app.ai.brief import BriefOutcome
from app.ai import evaluate
from app.ai.lane import lane
from app.ai.usage import Usage, cost_usd
from app.ai.schemas import Checklist
from app.ai.screening import ScreenOutcome
from app.config import settings

def _new_pool() -> AsyncConnectionPool:
    # These kwargs are exactly what the LangGraph Postgres saver requires.
    return AsyncConnectionPool(
        settings.database_url,
        open=False,
        min_size=4,
        max_size=20,  # shared by the LangGraph checkpointer, up to 5 concurrent screenings and API requests
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )


pool = _new_pool()


async def open_pool() -> None:
    # A closed pool cannot reopen and is tied to its event loop, so build a fresh one each time.
    global pool
    pool = _new_pool()
    await pool.open()


async def close_pool() -> None:
    await pool.close()


async def create_job(
    title: str, kualifikasi: str, persona: str, checklist: Checklist, by: str, details: dict | None = None
) -> dict:
    """details: salary_min, salary_max, show_salary, location, work_schedule (all optional)."""
    d = {"salary_min": None, "salary_max": None, "show_salary": False, "location": None, "work_schedule": None, **(details or {})}
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into jobs (title, kualifikasi, persona, checklist, created_by, salary_min, salary_max, show_salary, "
            "location, work_schedule, seniority) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning *",
            (title, kualifikasi, persona, Jsonb(checklist.model_dump()), by,
             d["salary_min"], d["salary_max"], d["show_salary"], d["location"], d["work_schedule"], checklist.seniority),
        )
        return await cur.fetchone()


async def set_job_details(job_id: str, details: dict) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "update jobs set salary_min = %(salary_min)s, salary_max = %(salary_max)s, show_salary = %(show_salary)s, "
            "location = %(location)s, work_schedule = %(work_schedule)s where id = %(id)s",
            {**details, "id": job_id},
        )
        return cur.rowcount == 1


async def job_by_external_ref(ref: str) -> dict | None:
    async with pool.connection() as conn:
        return await (await conn.execute("select * from jobs where external_ref = %s", (ref,))).fetchone()


async def last_inbound_email():
    async with pool.connection() as conn:
        return (await (await conn.execute("select max(at) as at from email_messages where direction = 'in'")).fetchone())["at"]


async def get_setting(key: str) -> dict | None:
    async with pool.connection() as conn:
        row = await (await conn.execute("select value from app_settings where key = %s", (key,))).fetchone()
        return row["value"] if row else None


async def set_setting(key: str, value: dict, user_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into app_settings (key, value, updated_by) values (%s, %s, %s) on conflict (key) do update "
            "set value = excluded.value, updated_by = excluded.updated_by, updated_at = now()",
            (key, Jsonb(value), user_id),
        )


async def open_jobs_public(job_id: str | None = None) -> list[dict]:
    """What the public careers page may show. Never expose the persona or the checklist."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id, title, kualifikasi, location, work_schedule, "
            "case when show_salary then salary_min end as salary_min, case when show_salary then salary_max end as salary_max "
            "from jobs where status = 'open' and (%s::uuid is null or id = %s::uuid) order by created_at desc",
            (job_id, job_id),
        )
        return await cur.fetchall()


async def applications_since(source: str, since) -> int:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select count(*) as n from applications where source = %s and created_at >= %s", (source, since))).fetchone()
        return row["n"]


async def application_by_external_id(source: str, external_id: str) -> str | None:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select id::text as id from applications where source = %s and external_id = %s", (source, external_id)
        )).fetchone()
        return row["id"] if row else None


async def get_job(job_id: str) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute("select * from jobs where id = %s", (job_id,))
        return await cur.fetchone()


async def update_checklist(job_id: str, checklist: Checklist) -> None:
    async with pool.connection() as conn:
        await conn.execute(  # bump version so CVs scored against an older checklist can be identified
            "update jobs set checklist = %s, checklist_version = checklist_version + 1 where id = %s",
            (Jsonb(checklist.model_dump()), job_id),
        )


FINISHED_STAGES = ("rejected", "withdrawn", "hired", "offer")  # nothing left for HR or the candidate to do


async def in_progress_count(job_id: str) -> int:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select count(*) as n from applications where job_id = %s and stage <> all(%s)", (job_id, list(FINISHED_STAGES)))).fetchone()
        return row["n"]


async def close_job(job_id: str) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute("update jobs set status = 'closed' where id = %s and status = 'open'", (job_id,))
        return cur.rowcount == 1


async def lock_job(job_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update jobs set status = 'open', locked_at = now() where id = %s and status = 'draft'",
            (job_id,),
        )


async def set_interview_link(job_id: str, url: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update jobs set interview_link = %s where id = %s", (url, job_id))


async def staff_emails() -> list[str]:
    async with pool.connection() as conn:
        # HR only: the CEO is not in the hiring flow
        cur = await conn.execute(
            "select u.email from auth.users u join profiles p on p.id = u.id where p.role = 'hr' and u.email is not null"
        )
        return [r["email"] for r in await cur.fetchall()]


async def record_ai_run(
    step: str, model: str, ok: bool, job_id: str | None = None, output: dict | None = None, error: str | None = None,
    usage: Usage | None = None, application_id: str | None = None,
) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into ai_runs (job_id, application_id, step, model, ok, output, error, input_tokens, output_tokens, cost_usd) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (job_id, application_id, step, model, ok, Jsonb(output) if output is not None else None, error,
             *(usage or (None, None)), cost_usd(usage)),
        )


async def create_application(
    job_id: str, cv_path: str, cv_filename: str, cv_mime: str, source: str = "upload", external_id: str | None = None,
    contact_override: dict | None = None, consent: bool = False,
) -> str:
    """source/external_id/contact_override/consent: portal intake fields; a repeat (source, external_id) raises
    psycopg.errors.UniqueViolation."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "insert into applications (job_id, stage, cv_path, cv_filename, cv_mime, source, external_id, contact_override, consent_at) "
            "values (%s, 'screening', %s, %s, %s, %s, %s, %s, case when %s then now() end) returning id",
            (job_id, cv_path, cv_filename, cv_mime, source, external_id,
             Jsonb(contact_override) if contact_override else None, consent),
        )
        app_id = (await cur.fetchone())["id"]
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage) values (%s, null, 'screening')", (app_id,)
        )
    return str(app_id)


async def set_candidate(application_id: str, candidate_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update applications set candidate_id = %s where id = %s", (candidate_id, application_id))


async def get_application(application_id: str) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.*, c.email, c.name as candidate_name, c.phone_e164, c.opted_out_at, j.title as job_title, j.checklist, j.interview_link, j.location, "
            "j.checklist_version as job_checklist_version from applications a "
            "join jobs j on j.id = a.job_id left join candidates c on c.id = a.candidate_id where a.id = %s",
            (application_id,),
        )
        return await cur.fetchone()


# --- HR takes a conversation over (20261209000029) -------------------------------------------------------------------
_TO_HR = "conversation = 'waiting_hr', hr_since = now(), hr_notified_at = null"
_TO_AGENT = ("conversation = 'agent', hr_since = null, hr_notified_at = null, agent_fallback_at = null, hr_reason = null, "
             "hr_offer_at = null, hr_offer_reason = null")
HR_OFFER_FOR = timedelta(hours=24)  # "Mau saya teruskan ke tim HR?": a yes after this is just a yes, not an answer to it
AGENT_STAGES = ("confirming", "interview_invited")  # the steps where the agent asks and the candidate answers
HR_SILENCE = timedelta(hours=12)  # after the candidate's last message, with no HR reply: the agent answers once
HR_IDLE = timedelta(days=3)  # no message either way: back to the agent


async def contact_conversation(channel: str, key: str) -> dict | None:
    """The candidate behind this number or address: id, conversation state and their latest application."""
    match = "c.phone_e164 = %s" if channel == "whatsapp" else "lower(c.email) = lower(%s)"
    async with pool.connection() as conn:
        return await (await conn.execute(
            "select c.id::text as id, c.conversation, c.hr_offer_at, (select a.id::text from applications a where a.candidate_id = c.id "
            f"order by a.created_at desc limit 1) as application_id from candidates c where {match} "
            "order by c.created_at desc limit 1", (key,))).fetchone()


async def note_inbound(candidate_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update candidates set last_in_at = now() where id = %s", (candidate_id,))


async def hand_to_hr(candidate_id: str, reason: str | None = None) -> bool:
    """True when it was the agent's until now. reason: why, shown to HR on the conversation page."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"update candidates set {_TO_HR}, hr_reason = %s, hr_offer_at = null, hr_offer_reason = null "
            "where id = %s and conversation = 'agent'", (_reason(reason), candidate_id))
        return cur.rowcount == 1


def _reason(text: str | None) -> str | None:
    return " ".join(text.split())[:300] or None if text else None


async def offer_hr(candidate_id: str, reason: str | None) -> None:
    """8 Dec 2026: the agent asked "Mau saya teruskan ke tim HR?"; a yes in the next message hands it over."""
    async with pool.connection() as conn:
        await conn.execute("update candidates set hr_offer_at = now(), hr_offer_reason = %s where id = %s",
                           (_reason(reason), candidate_id))


async def take_hr_offer(candidate_id: str) -> tuple[bool, str | None]:
    """The waiting offer, cleared: (was one waiting and fresh, its reason). Any next message ends the offer."""
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "update candidates c set hr_offer_at = null, hr_offer_reason = null from (select id, hr_offer_at, hr_offer_reason "
            "from candidates where id = %s for update) o where c.id = o.id returning o.hr_offer_at, o.hr_offer_reason",
            (candidate_id,))).fetchone()
    fresh = bool(row and row["hr_offer_at"] and datetime.now(timezone.utc) - row["hr_offer_at"] < HR_OFFER_FOR)
    return fresh, row["hr_offer_reason"] if fresh else None


async def hr_replied(candidate_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update candidates set conversation = 'hr', hr_replied_at = now(), hr_since = coalesce(hr_since, now()) "
            "where id = %s", (candidate_id,))


async def hand_back(candidate_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(f"update candidates set {_TO_AGENT} where id = %s", (candidate_id,))


async def agent_answered_for_hr(candidate_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update candidates set agent_fallback_at = now() where id = %s", (candidate_id,))


async def hr_fallbacks_due() -> list[dict]:
    """Conversations HR holds where the candidate wrote 12+ hours ago, HR has not replied since, and the agent has not
    answered that message yet: with the candidate's last message (channel, text, email subject and id)."""
    async with pool.connection() as conn:
        rows = await (await conn.execute(
            "select c.id::text as id, c.phone_e164, lower(c.email) as email from candidates c where c.conversation <> 'agent' "
            "and c.last_in_at <= now() - %s and (c.hr_replied_at is null or c.hr_replied_at < c.last_in_at) "
            "and (c.agent_fallback_at is null or c.agent_fallback_at < c.last_in_at)", (HR_SILENCE,))).fetchall()
        out = []
        for r in rows:
            last = await (await conn.execute(
                "select * from ((select 'whatsapp' as channel, body, null::text as subject, null::text as external_id, at "
                "from whatsapp_messages where direction = 'in' and %(phone)s::text is not null and phone_e164 = %(phone)s) "
                "union all (select via, body, subject, external_id, at from email_messages where direction = 'in' "
                "and %(email)s::text is not null and address = %(email)s)) m order by at desc limit 1",
                {"phone": r["phone_e164"], "email": r["email"]})).fetchone()
            if last:
                out.append({**r, **last})
        return out


async def hand_back_idle() -> int:
    """Back to the agent after 3 days with no message either way (and none from HR)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"update candidates set {_TO_AGENT} where conversation <> 'agent' and greatest(coalesce(last_in_at, '-infinity'), "
            "coalesce(hr_replied_at, '-infinity'), coalesce(agent_fallback_at, '-infinity'), coalesce(hr_since, '-infinity')) "
            "< now() - %s", (HR_IDLE,))
        return cur.rowcount


async def hr_to_notify() -> list[dict]:
    """Conversations the agent handed over that HR was not emailed about yet, with the latest application."""
    async with pool.connection() as conn:
        return await (await conn.execute(
            "update candidates c set hr_notified_at = now() where c.conversation = 'waiting_hr' and c.hr_notified_at is null "
            "returning coalesce(nullif(trim(c.name), ''), c.phone_e164, c.email) as name, (select a.id::text from applications a "
            "where a.candidate_id = c.id order by a.created_at desc limit 1) as application_id")).fetchall()


SLOT_STAGES = ("interview_booked", "offer", "hired")  # a booked interview slot stays theirs (8 Dec 2026)


async def set_stage(application_id: str, to_stage: str, by_user: str | None = None) -> None:
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute("select stage from applications where id = %s for update", (application_id,))
        from_stage = (await cur.fetchone())["stage"]
        if from_stage == to_stage:
            return
        await conn.execute(
            "update applications set stage = %s, updated_at = now() where id = %s", (to_stage, application_id)
        )
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage, by_user) values (%s, %s, %s, %s)",
            (application_id, from_stage, to_stage, by_user),
        )
        if to_stage not in SLOT_STAGES:  # left the interview (withdrew, rejected, rescreened): the slot is free again
            await conn.execute("update interview_slots set application_id = null where application_id = %s "
                               "and start_at > now()", (application_id,))
        if to_stage in AGENT_STAGES:  # a step the agent handles: the conversation goes back to it
            await conn.execute(
                f"update candidates c set {_TO_AGENT} from applications a where a.id = %s and c.id = a.candidate_id "
                "and c.conversation <> 'agent'", (application_id,))


def _x20(evaluation: dict | None, part: str) -> int | None:
    """Legacy 0-100 columns kept for reports and chat search: each 1-5 part score multiplied by 20."""
    v = evaluate.part_score(evaluation, part)
    return None if v is None else v * 20


async def save_screen(
    application_id: str, outcome: ScreenOutcome, model: str, checklist: Checklist, usage: Usage | None = None,
    checklist_version: int | None = None,
) -> None:
    """checklist_version: the version of `checklist`, read with it before the model call."""
    s = outcome.screen
    lane_name, lane_reasons = lane(s, checklist, outcome.error)
    async with pool.connection() as conn, conn.transaction():
        if s is None:
            await conn.execute(
                "update applications set ai_error = %s, lane = %s, lane_reasons = %s, updated_at = now() where id = %s",
                (outcome.error, lane_name, Jsonb(lane_reasons), application_id),
            )
        else:
            c, profile = s.contact, Jsonb(s.profile.model_dump())
            override = (await (await conn.execute(
                "select contact_override from applications where id = %s", (application_id,)
            )).fetchone() or {}).get("contact_override") or {}
            if override:  # what the candidate typed on the portal wins over what the AI read from the CV
                use = {}
                if (override.get("name") or "").strip():
                    use["name"] = override["name"].strip()
                if email.is_valid_address(override.get("email")):  # a typo on the portal must not drop a good CV address
                    use["email"] = override["email"]
                if phone_mod.normalize(override.get("phone")):
                    use["phone"] = override["phone"]
                c = c.model_copy(update=use)
                s = s.model_copy(update={"contact": c})  # every screen that shows the name reads screen.contact
            phone = phone_mod.normalize(c.phone)
            valid = email.is_valid_address(c.email)
            # The phone number is the primary key for matching the same person, followed by email.
            by_phone = phone and await (await conn.execute(
                "select id from candidates where phone_e164 = %s", (phone,)
            )).fetchone()
            if by_phone:
                cur = await conn.execute(
                    "update candidates set name = coalesce(%s, name), phone = coalesce(%s, phone), profile = %s, "
                    # the newest CV's address wins unless another candidate owns it
                    "email = case when %s and not exists (select 1 from candidates o "
                    "where lower(o.email) = lower(%s) and o.id <> candidates.id) then %s else email end where id = %s returning id",
                    (c.name, c.phone, profile, valid, c.email, c.email, by_phone["id"]),
                )
            # An address the API would refuse is no address: store none, so HR gets "Add email".
            elif valid:
                cur = await conn.execute(
                    "insert into candidates (name, email, phone, profile) values (%s, %s, %s, %s) "
                    "on conflict ((lower(email))) where email is not null do update set "
                    "name = coalesce(excluded.name, candidates.name), "
                    "phone = coalesce(excluded.phone, candidates.phone), profile = excluded.profile returning id",
                    (c.name, c.email, c.phone, profile),
                )
            else:  # keep the application's candidate (and any email HR added); insert only if there is none
                cur = await conn.execute(
                    "update candidates set name = coalesce(%s, name), phone = coalesce(%s, phone), profile = %s "
                    "where id = (select candidate_id from applications where id = %s) returning id",
                    (c.name, c.phone, profile, application_id),
                )
                if cur.rowcount == 0:
                    cur = await conn.execute(
                        "insert into candidates (name, phone, profile) values (%s, %s, %s) returning id",
                        (c.name, c.phone, profile),
                    )
            candidate_id = (await cur.fetchone())["id"]
            if phone:  # remember the normalized number unless another candidate already has it
                try:
                    async with conn.transaction():  # a savepoint: a parallel screen may take the number first
                        await conn.execute(
                            "update candidates set phone_e164 = %s where id = %s and phone_e164 is null "
                            "and not exists (select 1 from candidates o where o.phone_e164 = %s)",
                            (phone, candidate_id, phone),
                        )
                except psycopg.errors.UniqueViolation:
                    pass
            ev = s.evaluation.model_dump() if s.evaluation else None
            job = await (await conn.execute(
                # for share: a weight change waits for this screen, then re-scores it with the new weights
                "select j.seniority, j.weights from jobs j join applications a on a.job_id = j.id where a.id = %s for share of j",
                (application_id,),
            )).fetchone()
            overall, coverage = evaluate.score(ev, evaluate.weights_for(job["seniority"], job["weights"]))
            results = {r.item_id: r.status for r in s.results}
            stored = {**s.model_dump(), "qualification_gaps": evaluate.qualification_gaps(checklist, results)}
            await conn.execute(
                "update applications set candidate_id = %s, screen = %s, skills_score = %s, experience_score = %s, "
                "recommendation = %s, lane = %s, lane_reasons = %s, ai_error = null, updated_at = now(), "
                "overall_score = %s, weight_coverage = %s, eligibility = %s, potential = %s, "
                "checklist_version = coalesce(%s, (select checklist_version from jobs j where j.id = applications.job_id)) "
                "where id = %s",
                (
                    candidate_id, Jsonb(stored), _x20(ev, "competency"), _x20(ev, "experience"), s.recommendation,
                    lane_name, Jsonb(lane_reasons), overall, coverage if ev else None,
                    evaluate.eligibility(checklist, results), ev["potential"] if ev else None,
                    checklist_version, application_id,
                ),
            )
        await conn.execute(
            "insert into ai_runs (job_id, application_id, step, model, ok, output, error, input_tokens, output_tokens, cost_usd) "
            "select job_id, id, 'screen_cv', %s, %s, %s, %s, %s, %s, %s from applications where id = %s",
            (
                model,
                s is not None,
                Jsonb(s.model_dump()) if s else None,
                f"{outcome.error}: {outcome.detail}" if s is None else None,
                *(usage or (None, None)), cost_usd(usage),
                application_id,
            ),
        )


async def save_brief(application_id: str, outcome: BriefOutcome, model: str, usage: Usage | None = None) -> None:
    b = outcome.brief
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(
            "update applications set brief = %s, brief_error = %s, updated_at = now() where id = %s",
            (Jsonb(b.model_dump()) if b else None, None if b else outcome.error, application_id),
        )
        await conn.execute(
            "insert into ai_runs (job_id, application_id, step, model, ok, output, error, input_tokens, output_tokens, cost_usd) "
            "select job_id, id, 'brief', %s, %s, %s, %s, %s, %s, %s from applications where id = %s",
            (
                model,
                b is not None,
                Jsonb(b.model_dump()) if b else None,
                None if b else f"{outcome.error}: {outcome.detail}",
                *(usage or (None, None)), cost_usd(usage),
                application_id,
            ),
        )


async def mark_rejection_sent(application_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update applications set rejection_sent_at = now() where id = %s", (application_id,))


async def set_contact_state(application_id: str, state: str | None, reason: str | None = None) -> None:
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("update applications set contact_state = %s where id = %s", (state, application_id))
        if state == "wants_hr":  # every place the agent asks for HR hands the conversation over (20261209000029)
            await conn.execute(
                f"update candidates c set {_TO_HR}, hr_reason = %s, hr_offer_at = null, hr_offer_reason = null "
                "from applications a where a.id = %s and c.id = a.candidate_id and c.conversation = 'agent'",
                (_reason(reason), application_id))


async def open_confirmation(application_id: str, token_hash: str, expires_at: datetime, sent: bool) -> None:
    """A new link for the candidate, written once its email went out: earlier answers and the old link are dropped."""
    async with pool.connection() as conn:
        await conn.execute(
            "insert into confirmations (application_id, token_hash, expires_at, sent_at) "
            "values (%s, %s, %s, case when %s then now() end) "
            "on conflict (application_id) do update set token_hash = excluded.token_hash, expires_at = excluded.expires_at, "
            "sent_at = excluded.sent_at, send_after = null, responded_at = null, interest = null, salary_raw = null, salary_min = null, "
            "salary_max = null, salary_kind = null, domicile = null, start_date_text = null, availability = null, "
            "wants_hr = null, note = null, conflicts = null, updated_at = now()",
            (application_id, token_hash, expires_at, sent),
        )


async def rotate_confirmation_token(application_id: str, token_hash: str, expires_at: datetime) -> None:
    """A reminder's fresh link, keeping everything else."""
    async with pool.connection() as conn:
        await conn.execute(
            "update confirmations set token_hash = %s, expires_at = greatest(expires_at, %s), updated_at = now() "
            "where application_id = %s",
            (token_hash, expires_at, application_id),
        )


async def confirmation_by_token(token_hash: str) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select c.*, a.stage, a.job_id, coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(k.name), '')) as name, "
            "j.title as job_title, j.location, j.work_schedule, j.salary_min as job_salary_min, j.salary_max as job_salary_max, "
            "j.show_salary from confirmations c join applications a on a.id = c.application_id "
            "join jobs j on j.id = a.job_id left join candidates k on k.id = a.candidate_id where c.token_hash = %s",
            (token_hash,),
        )
        return await cur.fetchone()


async def save_confirmation_answer(application_id: str, answer: dict) -> bool:
    """Stores the candidate's answers; True when this was their first answer to this link."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "select responded_at from confirmations where application_id = %s for update", (application_id,)
        )
        first = (await cur.fetchone())["responded_at"] is None
        await conn.execute(
            "update confirmations set responded_at = coalesce(responded_at, now()), interest = %(interest)s, "
            "salary_raw = %(salary_raw)s, salary_min = %(salary_min)s, salary_max = %(salary_max)s, "
            "salary_kind = %(salary_kind)s, domicile = %(domicile)s, start_date_text = %(start_date_text)s, "
            "availability = %(availability)s, wants_hr = %(wants_hr)s, note = %(note)s, conflicts = %(conflicts)s, "
            "updated_at = now() where application_id = %(id)s",
            {**answer, "conflicts": Jsonb(answer["conflicts"]), "id": application_id},
        )
        return first


async def set_decision_note(application_id: str, note: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update applications set decision_note = %s where id = %s", (note[:500], application_id))


# Interview slots (decision 5 Dec 2026): HR enters them per job; candidates pick one by WhatsApp or email.

async def job_slots(job_id: str) -> list[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select s.id::text as id, s.start_at, s.end_at, s.application_id::text as application_id, "
            "coalesce(c.name, a.cv_filename) as candidate from interview_slots s "
            "left join applications a on a.id = s.application_id left join candidates c on c.id = a.candidate_id "
            "where s.job_id = %s and s.end_at > now() order by s.start_at", (job_id,))
        return await cur.fetchall()


async def open_job_ids() -> list[str]:
    async with pool.connection() as conn:
        return [r["id"] for r in await (await conn.execute("select id::text as id from jobs where status = 'open'")).fetchall()]


async def set_calcom_ids(job_id: str, event_type_id: int | None = None, schedule_id: int | None = None) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update jobs set calcom_event_type_id = coalesce(%s, calcom_event_type_id), "
            "calcom_schedule_id = coalesce(%s, calcom_schedule_id) where id = %s", (event_type_id, schedule_id, job_id))


async def book_slot_at(job_id: str, start_at, application_id: str) -> bool:
    """A Cal.com booking takes the job's free slot that starts then, so chat never offers it again."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "update interview_slots set application_id = %s where job_id = %s and start_at = %s and application_id is null",
            (application_id, job_id, start_at))
        return cur.rowcount == 1


async def free_slots(job_id: str, limit: int = 5) -> list[dict]:
    """The next free slots, soonest first; at least an hour ahead so nobody books one that is about to start."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id, start_at, end_at from interview_slots where job_id = %s and application_id is null "
            "and start_at > now() + interval '1 hour' order by start_at limit %s", (job_id, limit))
        return await cur.fetchall()


async def add_slot(job_id: str, start_at, end_at) -> dict | None:
    """None when the job already has a slot starting at that time."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into interview_slots (job_id, start_at, end_at) values (%s, %s, %s) on conflict (job_id, start_at) do nothing "
            "returning id::text as id, start_at, end_at", (job_id, start_at, end_at))
        return await cur.fetchone()


async def delete_free_slot(job_id: str, slot_id: str) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "delete from interview_slots where id = %s and job_id = %s and application_id is null", (slot_id, job_id))
        return cur.rowcount == 1


async def book_slot(slot_id: str, application_id: str) -> dict | None:
    """Takes a free slot for this application, atomically: two candidates can never get the same one. None: taken."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "update interview_slots s set application_id = %s from applications a where s.id = %s and s.application_id is null "
            "and a.id = %s and a.job_id = s.job_id returning s.id::text as id, s.start_at, s.end_at",
            (application_id, slot_id, application_id))
        return await cur.fetchone()


async def shortlisted_waiting(job_id: str) -> list[str]:
    """Approved candidates whose invite is held (no free slot yet)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id from applications where job_id = %s and stage = 'shortlisted' order by ready_at", (job_id,))
        return [r["id"] for r in await cur.fetchall()]


async def fit_inputs(application_id: str) -> dict | None:
    """What app.fit.missed needs for one application."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.lane, a.ai_error, a.recommendation, a.overall_score, a.weight_coverage, a.screen, j.checklist, "
            "j.seniority, j.weights, j.contact_min_score, j.contact_min_coverage, "
            "j.salary_max, j.location, j.interview_link, j.auto_advance, j.auto_level, "
            "to_jsonb(c) - 'token_hash' as answer from applications a join jobs j on j.id = a.job_id "
            "left join confirmations c on c.application_id = a.id where a.id = %s",
            (application_id,),
        )
        return await cur.fetchone()


async def set_scoring(job_id: str, seniority: str | None, weights: dict | None, min_score: int, min_coverage: int) -> int | None:
    """HR's seniority, weights and contact cut-offs; every stored evaluation of the job is re-scored by code with
    the new weights, so one job's candidates always share them. How many were re-scored; None when no such job."""
    w = evaluate.weights_for(seniority, weights)
    async with pool.connection() as conn, conn.transaction():
        if not await (await conn.execute(
            "update jobs set seniority = %s, weights = %s, contact_min_score = %s, contact_min_coverage = %s "
            "where id = %s returning id",
            (seniority, Jsonb(weights) if weights else None, min_score, min_coverage, job_id),
        )).fetchone():
            return None
        rows = await (await conn.execute(
            "select id, screen->'evaluation' as ev from applications where job_id = %s and screen ? 'evaluation' "
            "and screen->'evaluation' <> 'null'::jsonb", (job_id,),
        )).fetchall()
        async with conn.cursor() as cur:
            await cur.executemany(
                "update applications set overall_score = %s, weight_coverage = %s where id = %s",
                [(*evaluate.score(r["ev"], w), r["id"]) for r in rows],
            )
        return len(rows)


async def fit_waiting() -> list[dict]:
    """Answered candidates waiting for HR's approval, with what fit.missed needs: the morning email counts the fit."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id::text as application_id, a.lane, j.salary_max, j.location, j.interview_link, "
            "to_jsonb(c) - 'token_hash' as answer from applications a join jobs j on j.id = a.job_id "
            "join confirmations c on c.application_id = a.id "
            "where a.stage = 'confirming' and c.responded_at is not null and j.status = 'open'"
        )
        return await cur.fetchall()


async def queued_confirmations() -> list[str]:
    """Automatic requests held back by the sending hours whose time has come."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id::text as application_id from confirmations c join applications a on a.id = c.application_id "
            "where a.stage = 'confirming' and c.sent_at is null and c.send_after is not null and c.send_after <= now()"
        )
        return [r["application_id"] for r in await cur.fetchall()]


async def claim_queued_confirmation(application_id: str) -> bool:
    """Takes a due queued send for this run of the cron; False if it was sent, resent or closed meanwhile."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "update confirmations c set send_after = null from applications a where a.id = c.application_id "
            "and c.application_id = %s and a.stage = 'confirming' and c.sent_at is null and c.send_after <= now() "
            "returning c.application_id",
            (application_id,),
        )
        return await cur.fetchone() is not None


async def queue_confirmation(application_id: str, token_hash: str, expires_at: datetime, send_after: datetime) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into confirmations (application_id, token_hash, expires_at, send_after) values (%s, %s, %s, %s) "
            "on conflict (application_id) do update set token_hash = excluded.token_hash, expires_at = excluded.expires_at, "
            "send_after = excluded.send_after, sent_at = null, updated_at = now()",
            (application_id, token_hash, expires_at, send_after),
        )


async def mark_queued_sent(application_id: str, token_hash: str, expires_at: datetime) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update confirmations set token_hash = %s, expires_at = %s, sent_at = now(), send_after = null, "
            "updated_at = now() where application_id = %s",
            (token_hash, expires_at, application_id),
        )


async def set_auto_advance(job_id: str, enabled: bool, level: str | None = None) -> dict | None:
    """level None keeps the job's current one."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "update jobs set auto_advance = %s, auto_level = coalesce(%s, auto_level) where id = %s "
            "returning auto_advance, auto_level", (enabled, level, job_id))
        return await cur.fetchone()


async def mark_ready(application_id: str, by_user: str | None) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update applications set ready_at = now(), ready_by = %s where id = %s", (by_user, application_id)
        )


async def confirmations_waiting() -> list[dict]:
    """Candidates asked to confirm who haven't answered: for the reminder and the no-response mark."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id::text as application_id, c.sent_at, a.contact_state from confirmations c "
            "join applications a on a.id = c.application_id "
            "where a.stage = 'confirming' and c.responded_at is null and c.sent_at is not null "
            "and coalesce(a.contact_state, 'sent') in ('sent', 'no_response') "
            # someone answering on WhatsApp is not silent, even before their answers are complete
            "and not exists (select 1 from whatsapp_messages w join candidates k on k.phone_e164 = w.phone_e164 "
            "where k.id = a.candidate_id and w.direction = 'in' and w.at > c.sent_at)"
        )
        return await cur.fetchall()


async def opted_out(phone_e164: str) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select 1 from candidates where phone_e164 = %s and opted_out_at is not null", (phone_e164,)
        )
        return await cur.fetchone() is not None


async def log_whatsapp(
    direction: str, phone_e164: str, body: str, application_id: str | None = None, external_id: str | None = None,
    sent_by: str | None = None,
) -> bool:
    """False when this inbound message id was stored before (a redelivery). sent_by "hr": HR wrote it."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into whatsapp_messages (direction, phone_e164, body, application_id, external_id, sent_by) "
            "values (%s, %s, %s, %s, %s, %s) on conflict (external_id) do nothing returning id",
            (direction, phone_e164, body, application_id, external_id, sent_by),
        )
        return await cur.fetchone() is not None


async def application_ids_for_phone(phone_e164: str, stages: tuple[str, ...]) -> list[dict]:
    """The candidate's applications in these stages, newest first, with what a message needs to name them."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id::text as application_id, a.stage, j.title as job_title from applications a "
            "join candidates c on c.id = a.candidate_id join jobs j on j.id = a.job_id "
            "where c.phone_e164 = %s and a.stage = any(%s) order by a.created_at desc",
            (phone_e164, list(stages)),
        )
        return await cur.fetchall()


async def save_confirmation_draft(application_id: str, fields: dict) -> None:
    """Answers gathered over WhatsApp before they are complete: stored, but not yet an answer HR acts on."""
    sets = ", ".join(f"{k} = %({k})s" for k in fields)
    async with pool.connection() as conn:
        await conn.execute(
            f"update confirmations set {sets}, updated_at = now() where application_id = %(id)s and responded_at is null",
            {**{k: Jsonb(v) if k == "conflicts" else v for k, v in fields.items()}, "id": application_id},
        )


async def confirmation_row(application_id: str) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select c.*, j.title as job_title, j.location, j.work_schedule, j.salary_min as job_salary_min, "
            "j.salary_max as job_salary_max, j.show_salary from confirmations c join applications a on a.id = c.application_id "
            "join jobs j on j.id = a.job_id where c.application_id = %s",
            (application_id,),
        )
        return await cur.fetchone()


# The candidate agents' history marks HR's messages, so they never take HR's words for their own (6 Dec 2026)
_HR_MARK = "case when sent_by = 'hr' then '[Tim HR] ' || body else body end as body"


async def last_message_of(candidate_id: str) -> dict | None:
    """The candidate's latest message either way: channel ("whatsapp", "email" or "web"), direction, text, email
    subject and id."""
    async with pool.connection() as conn:
        c = await (await conn.execute("select phone_e164, lower(email) as email from candidates where id = %s", (candidate_id,))).fetchone()
        if not c:
            return None
        row = await (await conn.execute(
            "select * from ((select 'whatsapp' as channel, direction, body, null::text as subject, null::text as external_id, at "
            "from whatsapp_messages where %(phone)s::text is not null and phone_e164 = %(phone)s) "
            "union all (select via, direction, body, subject, external_id, at from email_messages "
            "where %(email)s::text is not null and address = %(email)s)) m order by at desc limit 1",
            {"phone": c["phone_e164"], "email": c["email"]})).fetchone()
        return {**row, "phone_e164": c["phone_e164"], "email": c["email"]} if row else None


async def newer_whatsapp_in(phone_e164: str, external_id: str) -> bool:
    """A later message from this number arrived while this one was being answered: that one answers both."""
    async with pool.connection() as conn:
        return await (await conn.execute(
            "select 1 from whatsapp_messages m join whatsapp_messages t on t.external_id = %s where m.phone_e164 = %s "
            "and m.direction = 'in' and m.id > t.id limit 1", (external_id, phone_e164))).fetchone() is not None


async def recent_whatsapp(phone_e164: str, limit: int = 12) -> list[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"select direction, {_HR_MARK} from (select direction, body, sent_by, at, id from whatsapp_messages where phone_e164 = %s "
            "order by at desc, id desc limit %s) m order by at, id",
            (phone_e164, limit),
        )
        return await cur.fetchall()


async def opt_out(phone_e164: str) -> bool:
    """Records STOP for this number, also when no CV came with it yet (a later CV links by the number and stays
    quiet). True the first time, so the STOP reply goes out once."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "update candidates set opted_out_at = now() where phone_e164 = %s and opted_out_at is null returning id",
            (phone_e164,),
        )
        if await cur.fetchone():
            return True
        cur = await conn.execute(
            "insert into candidates (phone_e164, opted_out_at) values (%s, now()) "
            "on conflict (phone_e164) where phone_e164 is not null do nothing returning id",
            (phone_e164,),
        )
        return await cur.fetchone() is not None


async def log_email(direction: str, address: str, body: str, application_id: str | None = None,
                    external_id: str | None = None, subject: str | None = None, verified: bool = True,
                    sent_by: str | None = None, via: str = "email") -> bool:
    """False when this inbound Message-ID was stored before (a redelivery). sent_by "hr": HR wrote it. via "web": the
    /karir chat, stored with the email conversation of the same address."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into email_messages (direction, address, body, application_id, external_id, subject, verified, sent_by, via) "
            "values (%s, lower(%s), %s, %s, %s, %s, %s, %s, %s) on conflict (external_id) do nothing returning id",
            (direction, address, body, application_id, external_id, subject, verified, sent_by, via),
        )
        return await cur.fetchone() is not None


async def attach_email(external_id: str, application_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update email_messages set application_id = %s where external_id = %s", (application_id, external_id))


async def application_ids_for_email(address: str, stages: tuple[str, ...]) -> list[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id::text as application_id, a.stage, j.title as job_title from applications a "
            "join candidates c on c.id = a.candidate_id join jobs j on j.id = a.job_id "
            "where lower(c.email) = lower(%s) and a.stage = any(%s) order by a.created_at desc",
            (address, list(stages)),
        )
        return await cur.fetchall()


# logged in to the /karir chat: a password, a session, or a message of theirs in the chat
_KARIR_LOGIN = ("(exists (select 1 from candidate_passwords where email = lower(%(a)s)) "
                "or exists (select 1 from candidate_sessions where email = lower(%(a)s)) "
                "or exists (select 1 from email_messages where address = lower(%(a)s) and via = 'web' and direction = 'in'))")


async def has_karir_login(address: str) -> bool:
    async with pool.connection() as conn:
        return (await (await conn.execute(f"select {_KARIR_LOGIN} as yes", {"a": address})).fetchone())["yes"]


async def post_to_karir_chat(address: str, body: str, application_id: str | None, sent_by: str | None = None) -> bool:
    """A follow-up also shown in the /karir chat, for a candidate who has logged in there (a password, a session, or
    a message of theirs in the chat). Skipped when the same text just went into the conversation by email: the chat
    shows that one already. True when posted."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into email_messages (direction, address, body, application_id, sent_by, via) "
            f"select 'out', lower(%(a)s), %(b)s, %(app)s, %(by)s, 'web' where {_KARIR_LOGIN} "
            "and not exists (select 1 from email_messages where address = lower(%(a)s) and direction = 'out' "
            "and body = %(b)s and at > now() - interval '5 minutes') returning id",
            {"a": address, "b": body, "app": application_id, "by": sent_by},
        )
        return await cur.fetchone() is not None


async def karir_messages(address: str, after: int = 0, limit: int = 200) -> list[dict]:
    """The /karir chat's view: this address's whole conversation (web and email), oldest first, newer than `after`."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id, direction, body, at, sent_by = 'hr' as hr from (select * from email_messages "
            "where address = lower(%s) and verified and id > %s order by id desc limit %s) m order by id",
            (address, after, limit),
        )
        return await cur.fetchall()


async def recent_email(address: str, limit: int = 12) -> list[dict]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"select direction, {_HR_MARK} from (select direction, body, sent_by, at, id from email_messages where address = lower(%s) "
            "and verified order by at desc, id desc limit %s) m order by at, id",  # a forged message never reaches the AI
            (address, limit),
        )
        return await cur.fetchall()


async def last_email_application(address: str, application_ids: list[str]) -> str | None:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select application_id::text as id from email_messages where address = lower(%s) "
            "and application_id = any(%s::uuid[]) order by at desc, id desc limit 1",
            (address, application_ids),
        )).fetchone()
        return row["id"] if row else None


# CV by chat (5 Dec 2026): a CV sent by WhatsApp or email waits here until its sender picks a job and consents.
CHAT_CV_DAYS = 7


async def add_chat_cv(channel: str, contact: str, path: str, mime: str, filename: str, message_id: str | None) -> int:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "insert into chat_cvs (channel, contact, storage_path, mime, filename, message_id) values (%s, %s, %s, %s, %s, %s) returning id",
            (channel, contact, path, mime, filename[:200], message_id),
        )).fetchone()
        return row["id"]


async def pending_chat_cv(channel: str, contact: str) -> dict | None:
    """The newest CV this contact sent that no application used yet, within CHAT_CV_DAYS."""
    async with pool.connection() as conn:
        return await (await conn.execute(
            "select * from chat_cvs where channel = %s and contact = %s and application_id is null "
            "and created_at > now() - make_interval(days => %s) order by created_at desc, id desc limit 1",
            (channel, contact, CHAT_CV_DAYS),
        )).fetchone()


async def set_chat_cv_job(cv_id: int, job_id: str | None) -> None:
    async with pool.connection() as conn:
        await conn.execute("update chat_cvs set job_id = %s where id = %s", (job_id, cv_id))


async def use_chat_cv(cv_id: int, application_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update chat_cvs set application_id = %s, job_id = null where id = %s", (application_id, cv_id))


async def old_chat_cvs(days: int = CHAT_CV_DAYS) -> list[dict]:
    """CVs no application used and not kept (SIMPAN), older than `days`: their files are deleted, then the rows."""
    async with pool.connection() as conn:
        return await (await conn.execute(
            "select id, storage_path from chat_cvs where application_id is null and keep is not true "
            "and created_at <= now() - make_interval(days => %s)",
            (days,),
        )).fetchall()


async def drop_chat_cvs(ids: list[int]) -> None:
    async with pool.connection() as conn:
        await conn.execute("delete from chat_cvs where id = any(%s)", (ids,))


async def mark_keep_asked(cv_id: int) -> None:
    async with pool.connection() as conn:
        await conn.execute("update chat_cvs set keep_asked_at = now() where id = %s", (cv_id,))


async def set_chat_cv_kept(cv_id: int, candidate_id: str | None = None, profile: dict | None = None) -> None:
    """CV bank: this CV stays for future openings (its sender agreed)."""
    async with pool.connection() as conn:
        await conn.execute(
            "update chat_cvs set keep = true, candidate_id = coalesce(%s, candidate_id), profile = coalesce(%s, profile) where id = %s",
            (candidate_id, Jsonb(profile) if profile else None, cv_id),
        )


async def bank_candidate(channel: str, contact: str, name: str | None, profile: dict | None) -> str:
    """The person behind a kept CV, found or made by number or address; a profile from screening is never overwritten."""
    if channel == "whatsapp":
        sql = ("insert into candidates (phone_e164, phone, name, profile) values (%s, %s, %s, %s) "
               "on conflict (phone_e164) where phone_e164 is not null do update set "
               "name = coalesce(candidates.name, excluded.name), profile = coalesce(candidates.profile, excluded.profile) returning id::text")
        args = (contact, contact, name, Jsonb(profile) if profile else None)
    else:
        sql = ("insert into candidates (email, name, profile) values (lower(%s), %s, %s) "
               "on conflict ((lower(email))) where email is not null do update set "
               "name = coalesce(candidates.name, excluded.name), profile = coalesce(candidates.profile, excluded.profile) returning id::text")
        args = (contact, name, Jsonb(profile) if profile else None)
    async with pool.connection() as conn:
        return (await (await conn.execute(sql, args)).fetchone())["id"]


async def forget_chat_cvs(channel: str, contact: str) -> list[str]:
    """HAPUS: the CVs this person sent by chat leave the bank. Files no application uses are deleted (their paths are
    returned for storage); a CV that became an application stays with it, out of the bank. A profile that only the bank
    gave a candidate with no application goes too."""
    async with pool.connection() as conn, conn.transaction():
        rows = await (await conn.execute(
            "delete from chat_cvs where channel = %s and contact = %s and application_id is null returning storage_path, candidate_id",
            (channel, contact))).fetchall()
        await conn.execute("update chat_cvs set keep = false where channel = %s and contact = %s", (channel, contact))
        for cid in {r["candidate_id"] for r in rows if r["candidate_id"]}:
            await conn.execute("update candidates set profile = null where id = %s and not exists "
                               "(select 1 from applications a where a.candidate_id = candidates.id)", (cid,))
        return [r["storage_path"] for r in rows]


async def applied_to_job(job_id: str, phone: str | None, email: str | None) -> bool:
    """This person already has an active application for this job, however it came in (withdrawn and rejected ones
    don't count, so they may upload a new CV and apply again)."""
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select 1 from applications a left join candidates c on c.id = a.candidate_id where a.job_id = %s "
            "and a.stage not in ('withdrawn', 'rejected') and ((%s::text is not null and (c.phone_e164 = %s or a.contact_override->>'phone' = %s)) "
            "or (%s::text is not null and (lower(c.email) = lower(%s) or lower(a.contact_override->>'email') = lower(%s)))) limit 1",
            (job_id, phone, phone, phone, email, email, email),
        )).fetchone()
        return row is not None


async def opt_in(channel: str, contact: str) -> bool:
    """MULAI: the candidate's own way back after STOP. True when they had opted out (so the confirmation goes once)."""
    where = "phone_e164 = %s" if channel == "whatsapp" else "lower(email) = lower(%s)"
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"update candidates set opted_out_at = null, opted_in_at = now() where {where} and opted_out_at is not null returning id",
            (contact,),
        )
        return bool(await cur.fetchall())


async def opt_out_email(address: str) -> bool:
    """STOP by email: like the WhatsApp STOP, nobody writes to this candidate again on any channel, also when no CV
    came with this address yet (a later CV links by the address and stays quiet). True the first time."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute(
            "update candidates set opted_out_at = now() where lower(email) = lower(%s) and opted_out_at is null returning id",
            (address,),
        )
        if await cur.fetchone():
            return True
        cur = await conn.execute(
            "insert into candidates (email, opted_out_at) values (lower(%s), now()) "
            "on conflict ((lower(email))) where email is not null do nothing returning id", (address,))
        return await cur.fetchone() is not None


async def email_opted_out(address: str) -> bool:
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select 1 from candidates where lower(email) = lower(%s) and opted_out_at is not null", (address,))).fetchone()
        return row is not None


async def applications_of_contact(channel: str, key: str, limit: int = 5) -> list[dict]:
    """This number's or address's applications, newest first: job title, stage and a booked interview's start."""
    match = "c.phone_e164 = %s" if channel == "whatsapp" else "lower(c.email) = lower(%s)"
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select j.title as job_title, a.stage, (select i.start_at from interviews i where i.application_id = a.id "
            "and i.status = 'booked' order by i.created_at desc limit 1) as interview_at "
            f"from candidates c join applications a on a.candidate_id = c.id join jobs j on j.id = a.job_id where {match} "
            "order by a.created_at desc limit %s", (key, limit))
        return await cur.fetchall()


# --- messages from people with no application ("Pesan tanpa lamaran") -----------------------------------------------
UNMATCHED_KEEP_DAYS = 30


async def said_recently(channel: str, key: str, text: str, hours: int = 24) -> bool:
    """Whether we sent exactly this text to this number/address in the last `hours` (the once-a-day reply)."""
    table, col, val = (("whatsapp_messages", "phone_e164", key) if channel == "whatsapp" else ("email_messages", "address", key.lower()))
    async with pool.connection() as conn:
        row = await (await conn.execute(
            f"select 1 from {table} where {col} = %s and direction = 'out' and body like %s "
            "and at > now() - make_interval(hours => %s) limit 1", (val, text[:60] + "%", hours))).fetchone()
        return row is not None


_UNMATCHED_WA = ("from whatsapp_messages m where m.direction = 'in' and not exists "
                 "(select 1 from candidates c where c.phone_e164 = m.phone_e164)")
_UNMATCHED_EMAIL = ("from email_messages m where m.direction = 'in' and not exists "
                    "(select 1 from candidates c where lower(c.email) = m.address)")


async def unmatched_messages(limit: int = 50) -> list[dict]:
    """Inbound messages the agent did not take up (no application waiting, or an unverified sender), newest first."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "(select 'whatsapp' as channel, m.id, m.phone_e164 as sender, null as subject, m.body, m.at, true as verified "
            "from whatsapp_messages m where m.direction = 'in' and m.application_id is null and m.handled_at is null) "
            "union all (select 'email', m.id, m.address, m.subject, m.body, m.at, m.verified from email_messages m "
            "where m.direction = 'in' and m.application_id is null and m.handled_at is null) order by at desc limit %s", (limit,))
        return await cur.fetchall()


_UNMATCHED = (
    "with m as ("
    "select 'whatsapp' as channel, id, phone_e164 as sender, phone_e164 as key, null::text as subject, body, at, true as verified "
    "from whatsapp_messages where direction = 'in' and application_id is null and handled_at is null "
    "union all select 'email', id, address, lower(address), subject, body, at, verified "
    "from email_messages where direction = 'in' and application_id is null and handled_at is null) "
)
SENDER_MESSAGES = 20  # messages shown per sender; marking the sender handled covers all of them


async def unmatched_senders(page: int, per_page: int) -> tuple[list[dict], int]:
    """The inbox grouped by sender (a number, or an address in any case), latest sender first: one page, and how many
    senders there are in all."""
    async with pool.connection() as conn:
        total = (await (await conn.execute(_UNMATCHED + "select count(distinct (channel, key)) as n from m")).fetchone())["n"]
        rows = await (await conn.execute(
            _UNMATCHED + "select channel, (array_agg(sender order by at desc))[1] as sender, count(*) as count, "
            "max(at) as last_at, bool_and(verified) as verified, jsonb_agg(jsonb_build_object('id', id, 'subject', subject, "
            "'body', body, 'at', at, 'verified', verified) order by at desc) as messages "
            "from m group by channel, key order by max(at) desc, channel, key limit %s offset %s",
            (per_page, (page - 1) * per_page),
        )).fetchall()
    return [{**r, "messages": r["messages"][:SENDER_MESSAGES]} for r in rows], total


async def mark_sender_handled(channel: str, sender: str) -> int:
    """Marks everything this sender wrote that is still in the inbox; how many messages that was."""
    sql = ("update whatsapp_messages set handled_at = now() where phone_e164 = %s" if channel == "whatsapp"
           else "update email_messages set handled_at = now() where lower(address) = lower(%s)")
    async with pool.connection() as conn:
        cur = await conn.execute(sql + " and direction = 'in' and application_id is null and handled_at is null", (sender,))
        return cur.rowcount


async def mark_handled(channel: str, message_id: int) -> bool:
    table = "whatsapp_messages" if channel == "whatsapp" else "email_messages"
    async with pool.connection() as conn:
        cur = await conn.execute(f"update {table} set handled_at = now() where id = %s and direction = 'in'", (message_id,))
        return cur.rowcount == 1


async def purge_unmatched(days: int = UNMATCHED_KEEP_DAYS) -> int:
    """Deletes what people with no application sent (and our replies to them) after `days`: no reason to keep it."""
    async with pool.connection() as conn:
        a = await conn.execute(
            "delete from whatsapp_messages m where m.at < now() - make_interval(days => %s) and m.application_id is null "
            "and not exists (select 1 from candidates c where c.phone_e164 = m.phone_e164)", (days,))
        b = await conn.execute(
            "delete from email_messages m where m.at < now() - make_interval(days => %s) and m.application_id is null "
            "and not exists (select 1 from candidates c where lower(c.email) = m.address)", (days,))
        return a.rowcount + b.rowcount


async def attach_whatsapp(external_id: str, application_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update whatsapp_messages set application_id = %s where external_id = %s", (application_id, external_id))


async def last_whatsapp_application(phone_e164: str, application_ids: list[str]) -> str | None:
    """The application this number was last talking about, among these."""
    async with pool.connection() as conn:
        row = await (await conn.execute(
            "select application_id::text as id from whatsapp_messages where phone_e164 = %s "
            "and application_id = any(%s::uuid[]) order by at desc, id desc limit 1",
            (phone_e164, application_ids),
        )).fetchone()
        return row["id"] if row else None


async def applications_in_stage(stage: str, job_id: str | None = None) -> list[str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id::text from applications where stage = %(stage)s "
            "and (%(job)s::uuid is null or job_id = %(job)s::uuid) order by created_at",
            {"stage": stage, "job": job_id},
        )
        return [r["id"] for r in await cur.fetchall()]


async def application_ids() -> list[str]:
    async with pool.connection() as conn:
        cur = await conn.execute("select id::text from applications order by created_at")
        return [r["id"] for r in await cur.fetchall()]


async def replace_cv(application_id: str, cv_filename: str, cv_mime: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update applications set cv_filename = %s, cv_mime = %s, cv_requested_at = null, updated_at = now() where id = %s",
            (cv_filename, cv_mime, application_id),
        )


async def claim_cv_request(application_id: str) -> bool:
    """True when this call opened the request: the candidate is asked for their CV once."""
    async with pool.connection() as conn:
        cur = await conn.execute("update applications set cv_requested_at = now() where id = %s and cv_requested_at is null",
                                 (application_id,))
        return cur.rowcount == 1


async def unclaim_cv_request(application_id: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("update applications set cv_requested_at = null where id = %s", (application_id,))


async def cv_requested_application(channel: str, key: str) -> dict | None:
    """This contact's application still waiting for the CV we asked for (newest first)."""
    match = "c.phone_e164 = %s" if channel == "whatsapp" else "lower(c.email) = lower(%s)"
    async with pool.connection() as conn:
        return await (await conn.execute(
            "select a.id::text as id, a.cv_path from applications a join candidates c on c.id = a.candidate_id "
            f"where {match} and a.cv_requested_at is not null and a.stage = 'needs_review' "
            "order by a.cv_requested_at desc limit 1", (key,))).fetchone()


async def set_candidate_phone(application_id: str, raw: str, phone_e164: str) -> None:
    """HR adds a WhatsApp number. As with an email, a number another candidate already has means the same
    person: the application moves to that candidate (phone is the primary key for matching the same person)."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute("select candidate_id from applications where id = %s for update", (application_id,))
        candidate_id = (await cur.fetchone())["candidate_id"]
        cur = await conn.execute(
            "select id from candidates where phone_e164 = %s and id is distinct from %s", (phone_e164, candidate_id)
        )
        existing = await cur.fetchone()
        if existing:
            await conn.execute("update applications set candidate_id = %s where id = %s", (existing["id"], application_id))
            await conn.execute(  # drop the old placeholder once nothing points at it
                "delete from candidates where id = %s and not exists (select 1 from applications where candidate_id = %s)",
                (candidate_id, candidate_id),
            )
        elif candidate_id:
            await conn.execute("update candidates set phone = %s, phone_e164 = %s where id = %s", (raw, phone_e164, candidate_id))
        else:
            cur = await conn.execute("insert into candidates (phone, phone_e164) values (%s, %s) returning id", (raw, phone_e164))
            await conn.execute(
                "update applications set candidate_id = %s where id = %s", ((await cur.fetchone())["id"], application_id)
            )


async def set_candidate_email(application_id: str, email: str) -> None:
    """Set the application's candidate email, creating the candidate if there is none. If another candidate
    already has this email (same person, another job), link the application to them instead."""
    async with pool.connection() as conn, conn.transaction():
        cur = await conn.execute("select candidate_id from applications where id = %s for update", (application_id,))
        candidate_id = (await cur.fetchone())["candidate_id"]
        cur = await conn.execute(
            "select id from candidates where lower(email) = lower(%s) and id is distinct from %s", (email, candidate_id)
        )
        existing = await cur.fetchone()
        if existing:
            await conn.execute("update applications set candidate_id = %s where id = %s", (existing["id"], application_id))
            await conn.execute(  # drop the old placeholder once nothing points at it
                "delete from candidates where id = %s and not exists (select 1 from applications where candidate_id = %s)",
                (candidate_id, candidate_id),
            )
        elif candidate_id:
            await conn.execute("update candidates set email = %s where id = %s", (email, candidate_id))
        else:
            cur = await conn.execute("insert into candidates (email) values (%s) returning id", (email,))
            await conn.execute(
                "update applications set candidate_id = %s where id = %s", ((await cur.fetchone())["id"], application_id)
            )


async def latest_interview(application_id: str) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select * from interviews where application_id = %s order by created_at desc, id desc limit 1",
            (application_id,),
        )
        return await cur.fetchone()


async def upsert_interview(
    application_id: str, calcom_uid: str, start_at: datetime, end_at: datetime | None, meeting_url: str | None
) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into interviews (application_id, calcom_uid, start_at, end_at, meeting_url) "
            "values (%s, %s, %s, %s, %s) on conflict (calcom_uid) do update set application_id = excluded.application_id, "
            "start_at = excluded.start_at, end_at = excluded.end_at, meeting_url = excluded.meeting_url, "
            "status = 'booked', updated_at = now()",
            (application_id, calcom_uid, start_at, end_at, meeting_url),
        )


async def find_interview(uids: list[str]) -> dict | None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select * from interviews where calcom_uid = any(%s) order by created_at desc, id desc limit 1", (uids,)
        )
        return await cur.fetchone()


INTERVIEW_FIELDS = {"calcom_uid", "start_at", "end_at", "meeting_url", "status", "notes"}


async def set_interview(interview_id: str, **fields) -> None:
    assert fields and fields.keys() <= INTERVIEW_FIELDS  # names are interpolated into the SQL
    sets = ", ".join(f"{k} = %s" for k in fields)
    async with pool.connection() as conn:
        await conn.execute(
            f"update interviews set {sets}, updated_at = now() where id = %s", (*fields.values(), interview_id)
        )


async def invite_sent(application_id: str, request: str) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute("select 1 from invite_sends where application_id = %s and request = %s", (application_id, request))
        return await cur.fetchone() is not None


async def mark_invite_sent(application_id: str, request: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("insert into invite_sends (application_id, request) values (%s, %s) on conflict do nothing",
                           (application_id, request))


async def has_open_invites() -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute("select exists (select 1 from applications where stage = 'interview_invited') as open")
        return (await cur.fetchone())["open"]


async def applications_waiting_for_booking(emails: list[str]) -> list[str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id from applications a join candidates c on c.id = a.candidate_id "
            "where a.stage = 'interview_invited' and lower(c.email) = any(%s)",
            ([e.lower() for e in emails],),
        )
        return [str(r["id"]) for r in await cur.fetchall()]


async def due_invite_reminders(older_than: timedelta) -> list[str]:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.id from applications a "
            "join (select application_id, max(at) as invited_at from stage_events "
            "      where to_stage = 'interview_invited' group by application_id) e on e.application_id = a.id "
            "where a.stage = 'interview_invited' and e.invited_at < now() - %s "
            "and not exists (select 1 from reminders r where r.application_id = a.id and r.stage = 'interview_invited')",
            (older_than,),
        )
        return [str(r["id"]) for r in await cur.fetchall()]


async def claim_reminder(application_id: str, stage: str) -> bool:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into reminders (application_id, stage) values (%s, %s) on conflict do nothing returning application_id",
            (application_id, stage),
        )
        return await cur.fetchone() is not None


async def release_reminder(application_id: str, stage: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("delete from reminders where application_id = %s and stage = %s", (application_id, stage))


async def unhandled_calcom_event(body_sha256: str) -> str | None:
    """A stored event whose handling never finished, so Cal.com's retry of the same body can run it again."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id from calcom_events where body_sha256 = %s and result is null", (body_sha256,)
        )
        row = await cur.fetchone()
        return str(row["id"]) if row else None


async def stale_calcom_events(older_than: timedelta) -> list[tuple[str, dict]]:
    """Stored events whose handling never finished, oldest first, for the cron sweep."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select id, payload from calcom_events where result is null and received_at < now() - %s order by received_at",
            (older_than,),
        )
        return [(str(r["id"]), r["payload"]) for r in await cur.fetchall()]


async def store_calcom_event(body_sha256: str, trigger: str | None, payload: dict) -> str | None:
    """Store a webhook event; None when this exact body was already stored (Cal.com retries)."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into calcom_events (body_sha256, trigger, payload) values (%s, %s, %s) "
            "on conflict (body_sha256) do nothing returning id",
            (body_sha256, trigger, Jsonb(payload)),
        )
        row = await cur.fetchone()
        return str(row["id"]) if row else None


async def set_calcom_event_result(event_id: str, application_id: str | None, result: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "update calcom_events set application_id = %s, result = %s where id = %s",
            (application_id, result, event_id),
        )
