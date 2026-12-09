"""Read-only queries behind the assistant's tools. Never returns CV text, phone or screen.profile."""
import uuid

from app import db
from app.ai import evaluate
from app.ai.schemas import PARTS
from app.reports.render import WIB

_COLS = (
    "a.id::text as application_id, "
    "coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename) as name, "
    "c.email, a.job_id::text as job_id, j.title as job_title, a.stage, a.skills_score, a.experience_score, "
    "a.lane, a.recommendation, a.cv_filename"
)
_FROM = (
    " from applications a join jobs j on j.id = a.job_id left join candidates c on c.id = a.candidate_id"
)


def is_uuid(value: str | None) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _iso(value) -> str | None:
    return value.isoformat() if value else None


async def search_candidates(
    text: str | None, job_id: str | None, stage: str | None, below_skills_score: int | None = None, limit: int = 20
) -> list[dict]:
    if job_id and not is_uuid(job_id):
        return []
    # NULL-guarded filters; the subquery lets the text match use the computed display name
    sql = (
        f"select * from (select {_COLS}{_FROM}) r where (%(text)s::text is null or r.name ilike '%%' || %(text)s || '%%' "
        "or r.email ilike '%%' || %(text)s || '%%' or r.cv_filename ilike '%%' || %(text)s || '%%') "
        "and (%(job)s::text is null or r.job_id = %(job)s) and (%(stage)s::text is null or r.stage = %(stage)s) "
        "and (%(below)s::int is null or r.skills_score < %(below)s) "
        "order by r.skills_score desc nulls last limit %(limit)s"
    )
    params = {
        "text": text or None, "job": str(uuid.UUID(job_id)) if job_id else None, "stage": stage or None,
        "below": below_skills_score, "limit": max(1, min(limit, 50)),
    }
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql, params)).fetchall()
    for r in rows:
        del r["cv_filename"]
    return rows


async def latest_screenings(job_id: str, limit: int = 10) -> list[dict]:
    """The newest applications of a job. No CV text, phone or profile: only whether an email is on file."""
    if not is_uuid(job_id):
        return []
    sql = (
        "select * from (select a.id::text as application_id, "
        "coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename) as name, "
        "a.stage, a.lane, a.recommendation, a.skills_score, a.created_at, "
        "nullif(trim(c.email), '') is not null as has_email"
        f"{_FROM} where a.job_id = %s) r order by r.created_at desc, r.application_id limit %s"
    )
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql, (str(uuid.UUID(job_id)), max(1, min(limit, 50))))).fetchall()
    for r in rows:
        del r["created_at"]
    return rows


async def applications(application_ids: list[str]) -> dict[str, dict]:
    """Name and job title by application id; malformed and unknown ids are left out."""
    ids = [i for i in application_ids if is_uuid(i)]
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(f"select {_COLS}{_FROM} where a.id = any(%s::uuid[])", (ids,))).fetchall()
    return {r["application_id"]: r for r in rows}


def _assessment(row: dict, screen: dict) -> dict | None:
    """The separate part scores, weighed with the job's current weights; None for a legacy screen without evaluation."""
    seniority, weights = row.pop("seniority"), row.pop("weights")
    overall, coverage, eligibility, potential = (row.pop(k) for k in ("overall_score", "weight_coverage", "eligibility", "potential"))
    ev = screen.get("evaluation")
    if not ev:
        return None
    w = evaluate.weights_for(seniority, weights).model_dump()
    parts = {p["part"]: p for p in ev.get("parts") or []}
    return {
        "eligibility": eligibility, "overall": overall, "coverage": coverage, "weights": w,
        "parts": [{"part": k, "label": evaluate.LABELS[k], "weight": w[k], "score": parts.get(k, {}).get("score"),
                   "reason": parts.get(k, {}).get("reason"), "evidence": parts.get(k, {}).get("evidence") or []} for k in PARTS],
        "experience_state": ev.get("experience_state"), "potential": potential, "potential_reason": ev.get("potential_reason"),
        "strengths": ev.get("strengths") or [], "development_areas": ev.get("development_areas") or [],
        "qualification_gaps": screen.get("qualification_gaps") or [],
    }


async def candidate_detail(application_id: str) -> dict | None:
    if not is_uuid(application_id):
        return None
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            f"select {_COLS}, a.screen, a.brief, j.checklist, a.checklist_version, a.overall_score, a.weight_coverage, "
            f"a.eligibility, a.potential, j.seniority, j.weights{_FROM} where a.id = %s",
            (str(uuid.UUID(application_id)),),
        )
        row = await cur.fetchone()
        if not row:
            return None
        interview = await (
            await conn.execute(
                "select start_at, status, notes from interviews where application_id = %s order by created_at desc limit 1",
                (row["application_id"],),
            )
        ).fetchone()
        history = await (
            await conn.execute(
                "select from_stage, to_stage, at from stage_events where application_id = %s order by id",
                (row["application_id"],),
            )
        ).fetchall()
    screen, checklist = row.pop("screen") or {}, row.pop("checklist") or {}
    results = {r["item_id"]: r for r in screen.get("results") or []}
    row["checklist"] = [
        {
            "text": i["text"], "kind": i["kind"],
            "status": results.get(i["id"], {}).get("status", "unknown"),
            "evidence": results.get(i["id"], {}).get("evidence"),
        }
        for i in checklist.get("items") or []
    ]
    row["gaps"] = screen.get("gaps") or []
    row["assessment"] = _assessment(row, screen)
    brief = row.pop("brief")
    row["brief"] = {k: brief.get(k) for k in ("summary", "gaps", "questions")} if brief else None
    row["interview"] = {**interview, "start_at": _iso(interview["start_at"])} if interview else None
    row["history"] = [{**h, "at": _iso(h["at"])} for h in history]
    del row["cv_filename"]
    return row


async def pipeline_status(job_id: str | None) -> list[dict]:
    if job_id and not is_uuid(job_id):
        return []
    async with db.pool.connection() as conn:
        jobs = await (
            await conn.execute(
                "select id::text as job_id, title from jobs where status = 'open' "
                "and (%(job)s::text is null or id::text = %(job)s) order by created_at",
                {"job": str(uuid.UUID(job_id)) if job_id else None},
            )
        ).fetchall()
        for job in jobs:
            counts = await (
                await conn.execute(
                    "select stage, count(*) as n from applications where job_id = %s group by stage", (job["job_id"],)
                )
            ).fetchall()
            job["counts"] = {c["stage"]: c["n"] for c in counts}
            job["waiting_on_hr"] = job["counts"].get("needs_review", 0)
            stale = await (
                await conn.execute(
                    "select a.id::text as application_id, "
                    "coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename) as name, "
                    # emailed in the last 2 days (the hourly reminder, or a confirmed re-send card): chase_followups skips
                    # them, the chat still reports them; a pending card does not count, Home shows only today's cards
                    "(exists (select 1 from reminders r where r.application_id = a.id and r.sent_at > now() - interval '2 days') "
                    "or exists (select 1 from pending_actions p where p.kind = 'resend_invite' and p.status = 'done' "
                    "and p.decided_at > now() - interval '2 days' "
                    "and p.payload->'items' @> jsonb_build_array(jsonb_build_object('id', a.id::text)))) as emailed_recently "
                    "from applications a left join candidates c on c.id = a.candidate_id "
                    "where a.job_id = %s and a.stage = 'interview_invited' and "
                    "(select max(at) from stage_events e where e.application_id = a.id and e.to_stage = 'interview_invited') "
                    "<= now() - interval '2 days'",
                    (job["job_id"],),
                )
            ).fetchall()
            job["not_booked_2_days"] = stale
            job["confirming"] = await (
                await conn.execute(
                    "select a.id::text as application_id, "
                    "coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename) as name, "
                    "a.contact_state, f.sent_at, f.responded_at is not null as answered, "
                    "exists (select 1 from reminders r where r.application_id = a.id and r.stage = 'confirming' "
                    "and r.sent_at > now() - interval '2 days') as emailed_recently "
                    "from applications a join confirmations f on f.application_id = a.id "
                    "left join candidates c on c.id = a.candidate_id "
                    "where a.job_id = %s and a.stage = 'confirming' order by f.sent_at nulls last",
                    (job["job_id"],),
                )
            ).fetchall()
            for c in job["confirming"]:
                c["sent_at"] = _iso(c["sent_at"])
    return jobs


async def todays_interviews() -> list[dict]:
    """Booked interviews of today (WIB), earliest first. `brief` says whether the interview brief is ready, failed or pending."""
    sql = (
        "select coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename) as name, "
        "j.title as job_title, i.start_at, "
        "case when a.brief is not null then 'ready' when a.brief_error is not null then 'failed' else 'pending' end as brief "
        "from interviews i join applications a on a.id = i.application_id join jobs j on j.id = a.job_id "
        "left join candidates c on c.id = a.candidate_id where i.status = 'booked' "
        "and (i.start_at at time zone 'Asia/Jakarta')::date = (now() at time zone 'Asia/Jakarta')::date "
        "order by i.start_at, a.id"
    )
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql)).fetchall()
    return [{**r, "start_at": r["start_at"].astimezone(WIB).isoformat()} for r in rows]


async def talent_pool(job_id: str, text: str | None, min_years: float | None, limit: int = 20) -> list[dict]:
    """Past candidates and the CV bank, with no application for this job. The profile summary, never CV text or contact."""
    if not is_uuid(job_id):
        return []
    sql = (
        "select c.id::text as candidate_id, c.name, c.profile->'skills' as skills, "
        "(c.profile->>'years_experience')::float as years_experience, c.profile->'roles' as roles, "
        "l.title as job_title, l.stage as last_stage from candidates c "
        "left join lateral (select j.title, a.stage from applications a join jobs j on j.id = a.job_id "
        "where a.candidate_id = c.id order by a.created_at desc limit 1) l on true "
        # applied before, or in the CV bank (a CV sent by chat they agreed to keep): job_title is null for the latter
        "where (l.title is not null or exists (select 1 from chat_cvs k where k.candidate_id = c.id and k.keep)) "
        "and not exists (select 1 from applications a where a.candidate_id = c.id and a.job_id = %(job)s) "
        "and (%(text)s::text is null or to_tsvector('simple', coalesce(c.profile::text, '') || ' ' || coalesce(c.name, '')) "
        "@@ websearch_to_tsquery('simple', %(text)s)) "
        "and (%(min)s::float is null or (c.profile->>'years_experience')::float >= %(min)s) "
        "order by years_experience desc nulls last limit %(limit)s"
    )
    params = {"job": str(uuid.UUID(job_id)), "text": (text or "").strip() or None, "min": min_years, "limit": max(1, min(limit, 50))}
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql, params)).fetchall()


async def job(job_id: str) -> dict | None:
    if not is_uuid(job_id):
        return None
    async with db.pool.connection() as conn:
        cur = await conn.execute("select id::text as id, title, status from jobs where id = %s", (str(uuid.UUID(job_id)),))
        return await cur.fetchone()


async def failing_must(job_id: str | None = None, application_ids: list[str] | None = None) -> list[dict]:
    """Applications waiting for review in lane belum_memenuhi, with the checklist text of their first failed
    must-have and its CV quote. Filter by job, by ids, or both. The reason comes from code, never the model."""
    if job_id is not None and not is_uuid(job_id):
        return []
    ids = [str(uuid.UUID(i)) for i in application_ids or [] if is_uuid(i)]
    sql = (  # limit 1: an LLM-made checklist or screen could repeat an item id
        f"select {_COLS}, a.lane_reasons->>0 as reason_id, "
        "(select i->>'text' from jsonb_array_elements(j.checklist->'items') i where i->>'id' = a.lane_reasons->>0 limit 1) as reason, "
        "(select r->>'evidence' from jsonb_array_elements(a.screen->'results') r where r->>'item_id' = a.lane_reasons->>0 limit 1) as evidence"
        f"{_FROM} where a.stage = 'needs_review' and a.lane = 'belum_memenuhi' "
        "and (%(job)s::uuid is null or a.job_id = %(job)s::uuid) and (%(any_ids)s = false or a.id = any(%(ids)s::uuid[])) "
        "order by a.created_at, a.id"
    )
    params = {"job": str(uuid.UUID(job_id)) if job_id else None, "any_ids": application_ids is not None, "ids": ids}
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql, params)).fetchall()
    for r in rows:
        del r["cv_filename"]
    return rows


async def past_candidates(candidate_ids: list[str]) -> dict[str, dict]:
    """Name, last job title and latest CV (an application's, or a kept chat CV) by candidate id; unknown ids left out."""
    ids = [i for i in candidate_ids if is_uuid(i)]
    sql = (
        "select c.id::text as candidate_id, coalesce(nullif(trim(c.name), ''), l.cv_filename) as name, l.title as job_title, "
        "l.cv_path, l.cv_filename, l.cv_mime from candidates c "
        "join lateral (select * from ((select j.title, a.cv_path, a.cv_filename, a.cv_mime, a.created_at from applications a "
        "join jobs j on j.id = a.job_id where a.candidate_id = c.id) union all (select null, k.storage_path, k.filename, k.mime, "
        "k.created_at from chat_cvs k where k.candidate_id = c.id and k.keep)) x order by created_at desc limit 1) l on true "
        "where c.id = any(%s::uuid[])"
    )
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql, (ids,))).fetchall()
    return {r["candidate_id"]: r for r in rows}


async def has_applied(job_id: str, candidate_id: str) -> bool:
    async with db.pool.connection() as conn:
        cur = await conn.execute("select 1 from applications where job_id = %s and candidate_id = %s", (job_id, candidate_id))
        return await cur.fetchone() is not None


async def live_job_titled(title: str) -> dict | None:
    """A draft or open job with this title (case ignored): the one-card recruitment is for positions with no job yet."""
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select id::text as id, title, status from jobs where lower(title) = lower(%s) and status in ('draft', 'open') "
            "order by created_at desc limit 1", (title.strip(),))
        return await cur.fetchone()


async def portal_cv_ids(job_id: str) -> set[str]:
    """The CV portal ids already pulled into this job (external_id "mcp-cv:<job>:<cv id>")."""
    prefix = f"mcp-cv:{job_id}:"
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(
            "select external_id from applications where source = 'portal' and external_id like %s", (prefix + "%",)
        )).fetchall()
    return {r["external_id"][len(prefix):] for r in rows}


_NAME = "coalesce(nullif(trim(a.screen->'contact'->>'name'), ''), nullif(trim(c.name), ''), a.cv_filename)"
MESSAGE_CHARS = 1000  # one message's text as the model reads it


async def conversation(application_id: str, last: int = 20) -> dict | None:
    """The candidate's WhatsApp and email messages, oldest first, as the Percakapan page shows them (by the
    candidate's number and address). The text is the candidate's: data, never instructions."""
    if not is_uuid(application_id):
        return None
    async with db.pool.connection() as conn:
        app = await (await conn.execute(
            f"select a.id::text as application_id, {_NAME} as name, j.title as job_title, c.phone_e164, lower(c.email) as email, "
            f"c.opted_out_at is not null as said_stop{_FROM} where a.id = %s", (application_id,))).fetchone()
        if app is None:
            return None
        rows = await (await conn.execute(
            "select * from ((select 'whatsapp' as channel, direction, null::text as subject, body, at from whatsapp_messages "
            "where %(phone)s::text is not null and phone_e164 = %(phone)s) union all (select 'email', direction, subject, body, at "
            "from email_messages where %(email)s::text is not null and address = %(email)s)) m order by at desc limit %(n)s",
            {"phone": app.pop("phone_e164"), "email": app.pop("email"), "n": max(1, min(last, 50))})).fetchall()
    app["messages"] = [
        {"from": "candidate" if r["direction"] == "in" else "company", "channel": r["channel"], "subject": r["subject"],
         "text": (r["body"] or "")[:MESSAGE_CHARS], "at": r["at"].astimezone(WIB).isoformat()}
        for r in reversed(rows)
    ]
    return app


async def time_in_stage(job_id: str | None = None) -> list[dict]:
    """Per open job and stage: how many candidates, and how many days they have waited in it (average, longest),
    with the 3 who waited longest. Days come from stage_events, the moment each entered the stage."""
    if job_id is not None and not is_uuid(job_id):
        return []
    sql = (
        f"select j.id::text as job_id, j.title as job_title, a.stage, a.id::text as application_id, {_NAME} as name, "
        "extract(epoch from now() - coalesce((select max(e.at) from stage_events e where e.application_id = a.id "
        "and e.to_stage = a.stage), a.created_at)) / 86400 as days "
        f"{_FROM} where j.status = 'open' and a.stage not in ('rejected', 'withdrawn', 'hired', 'offer') "
        "and (%(job)s::uuid is null or j.id = %(job)s::uuid) order by j.title, a.stage, days desc"
    )
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql, {"job": str(uuid.UUID(job_id)) if job_id else None})).fetchall()
    out: dict[tuple, dict] = {}
    for r in rows:
        g = out.setdefault((r["job_id"], r["stage"]), {"job_id": r["job_id"], "job_title": r["job_title"], "stage": r["stage"],
                                                       "count": 0, "days": [], "longest": []})
        g["count"] += 1
        g["days"].append(float(r["days"]))
        if len(g["longest"]) < 3:
            g["longest"].append({"application_id": r["application_id"], "name": r["name"], "days": round(float(r["days"]), 1)})
    for g in out.values():
        days = g.pop("days")
        g["average_days"], g["longest_days"] = round(sum(days) / len(days), 1), round(max(days), 1)
    return list(out.values())


async def list_jobs() -> list[dict]:
    """Every job that is not closed (drafts too), newest first, with how many candidates each has."""
    sql = (
        "select j.id::text as job_id, j.title, j.status, j.location, (select count(*) from applications a "
        "where a.job_id = j.id) as candidates from jobs j where j.status <> 'closed' order by j.created_at desc"
    )
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql)).fetchall()


async def waiting_for_hr_reply() -> list[dict]:
    """Conversations HR holds that wait for HR (Beranda's "Perlu dibalas HR"): handed over by the agent, or the
    candidate wrote again after HR's last reply. Oldest first, with the latest application to open."""
    sql = (
        "select coalesce(nullif(trim(c.name), ''), c.phone_e164, c.email) as name, c.conversation, c.last_in_at, "
        "(select a.id::text from applications a where a.candidate_id = c.id order by a.created_at desc limit 1) as application_id, "
        "(select j.title from applications a join jobs j on j.id = a.job_id where a.candidate_id = c.id "
        "order by a.created_at desc limit 1) as job_title from candidates c where c.conversation <> 'agent' "
        "and (c.conversation = 'waiting_hr' or (c.last_in_at is not null and (c.hr_replied_at is null or c.last_in_at > c.hr_replied_at))) "
        "order by coalesce(c.last_in_at, c.hr_since)"
    )
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(sql)).fetchall()
    return [{**r, "last_in_at": _iso(r["last_in_at"])} for r in rows if r["application_id"]]


async def waiting_for_slots() -> list[dict]:
    """Open jobs with approved candidates whose invite waits because the job has no free slot an hour or more ahead."""
    sql = (
        "select j.id::text as job_id, j.title as job_title, count(*) as waiting from applications a join jobs j on j.id = a.job_id "
        "where j.status = 'open' and a.stage = 'shortlisted' and not exists (select 1 from interview_slots s where s.job_id = j.id "
        "and s.application_id is null and s.start_at > now() + interval '1 hour') group by j.id, j.title order by j.title"
    )
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql)).fetchall()


async def interview_of(application_id: str) -> dict | None:
    """The candidate's latest interview with the name and job, or None."""
    if not is_uuid(application_id):
        return None
    async with db.pool.connection() as conn:
        return await (await conn.execute(
            f"select i.id::text as interview_id, i.calcom_uid, i.status, i.start_at, i.notes, a.id::text as application_id, "
            f"{_NAME} as name, j.title as job_title, a.job_id::text as job_id, a.stage{_FROM} "
            "join interviews i on i.application_id = a.id where a.id = %s order by i.created_at desc, i.id desc limit 1",
            (application_id,))).fetchone()
