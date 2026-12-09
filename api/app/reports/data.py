"""Report data straight from SQL. Plain JSON-able dicts; never CV text, phone or screen.profile."""
from datetime import datetime, timezone

from app import db
from app.calcom import candidate_name
from app.chat import queries

_FINALIST_STAGES = ["offer", "interview_booked", "interview_invited", "shortlisted"]
_DAY = "floor(extract(epoch from now() - {}) / 86400)::int"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def ai_costs(job_ids: list[str]) -> dict[str, dict]:
    """Per job: AI cost in USD (every recorded call, retries included) and how many candidates HR approved as
    Siap wawancara. Numbers from SQL; rupiah comes from settings.usd_idr at display time (cost_idr)."""
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(
            "select j.id::text as job_id, "
            "coalesce((select sum(r.cost_usd) from ai_runs r where r.job_id = j.id), 0)::float as usd, "
            "(select count(*) from applications a where a.job_id = j.id and a.ready_at is not null)::int as ready "
            "from jobs j where j.id = any(%s::uuid[])",
            (job_ids,),
        )).fetchall()
    return {r["job_id"]: {"usd": r["usd"], "ready": r["ready"]} for r in rows}


async def attention() -> dict:
    async with db.pool.connection() as conn:
        jobs = await (await conn.execute("select id::text as job_id, title from jobs where status = 'open' order by title")).fetchall()
        rows = await (
            await conn.execute(
                "select a.job_id::text as job_id, a.id::text as application_id, a.stage, a.cv_filename, c.name as candidate_name, "
                "jsonb_build_object('contact', a.screen->'contact') as screen, "
                f"{_DAY.format('(select max(e.at) from stage_events e where e.application_id = a.id and e.to_stage = a.stage)')} as days_in_stage, "
                f"{_DAY.format('li.ended')} as days_since_interview, li.status as interview_status "
                "from applications a join jobs j on j.id = a.job_id left join candidates c on c.id = a.candidate_id "
                "left join lateral (select status, coalesce(end_at, start_at + interval '1 hour') as ended from interviews "
                "where application_id = a.id order by created_at desc limit 1) li on true where j.status = 'open'"
            )
        ).fetchall()
    by_job = {j["job_id"]: {**j, "counts": {}, "stuck": {"review": [], "not_booked": [], "decision": [], "to_notify": []}} for j in jobs}
    for r in rows:
        if not (job := by_job.get(r["job_id"])):  # a job opened between the two queries
            continue
        job["counts"][r["stage"]] = job["counts"].get(r["stage"], 0) + 1
        age = r["days_in_stage"] or 0
        stuck = (
            ("review", age) if r["stage"] == "needs_review" and age >= 2
            else ("not_booked", age) if r["stage"] == "interview_invited" and age >= 2
            else ("decision", r["days_since_interview"])
            if r["stage"] == "interview_booked" and r["interview_status"] == "booked" and (r["days_since_interview"] or 0) >= 1
            else ("to_notify", age) if r["stage"] == "rejected_pending"
            else None
        )
        if stuck:
            job["stuck"][stuck[0]].append(
                {"application_id": r["application_id"], "name": candidate_name(r), "days": stuck[1]}
            )
    costs = await ai_costs(list(by_job))
    for job in by_job.values():
        for items in job["stuck"].values():
            items.sort(key=lambda i: (-i["days"], i["name"] or "", i["application_id"]))
        job["ai_cost"] = costs.get(job["job_id"], {"usd": 0.0, "ready": 0})
    return {"generated_at": _now(), "jobs": list(by_job.values())}


async def finalists(job_id: str) -> dict | None:
    if not queries.is_uuid(job_id):
        return None
    async with db.pool.connection() as conn:
        job = await (await conn.execute("select id::text as job_id, title from jobs where id = %s", (job_id,))).fetchone()
        if not job:
            return None
        ids = await (
            await conn.execute(
                "select id::text as id from applications where job_id = %s and stage = any(%s) "
                "order by array_position(%s::text[], stage), skills_score desc nulls last, id limit 5",
                (job_id, _FINALIST_STAGES, _FINALIST_STAGES),
            )
        ).fetchall()
    out = []
    for i in ids:
        d = await queries.candidate_detail(i["id"])
        counts = {k: [c for c in d["checklist"] if c["kind"] == k] for k in ("must", "nice")}
        out.append({
            "application_id": d["application_id"], "name": d["name"], "stage": d["stage"],
            "skills_score": d["skills_score"], "experience_score": d["experience_score"],
            "must_met": sum(c["status"] == "met" for c in counts["must"]), "must_total": len(counts["must"]),
            "nice_met": sum(c["status"] == "met" for c in counts["nice"]), "nice_total": len(counts["nice"]),
            "gaps": d["gaps"], "interview": d["interview"],
            "brief_summary": (d["brief"] or {}).get("summary"),
            "evidence": [
                {"item": c["text"], "status": c["status"], "quote": c["evidence"]}
                for c in d["checklist"] if c["status"] in ("met", "partly")
            ],
        })
    ai_cost = (await ai_costs([job["job_id"]])).get(job["job_id"])
    return {"job_id": job["job_id"], "title": job["title"], "generated_at": _now(), "finalists": out, "ai_cost": ai_cost}


async def pass_rates(job_id: str) -> dict:
    if not queries.is_uuid(job_id):
        return {"screened": 0, "items": []}
    async with db.pool.connection() as conn:
        job = await (await conn.execute("select checklist from jobs where id = %s", (job_id,))).fetchone()
        screens = await (
            await conn.execute(
                "select screen->'results' as results from applications where job_id = %s and screen is not null", (job_id,)
            )
        ).fetchall()
    screened = len(screens)
    met: dict[str, int] = {}
    for s in screens:
        for r in s["results"] or []:
            met[r["item_id"]] = met.get(r["item_id"], 0) + (r["status"] == "met")
    items = [
        {
            "id": i["id"], "text": i["text"], "kind": i["kind"], "met": met.get(i["id"], 0),
            "pct": 100 * met.get(i["id"], 0) // screened if screened else 0,  # floored: 14.8% never shows as the 15% it is under
        }
        for i in ((job or {}).get("checklist") or {}).get("items") or []
        if i["kind"] in ("must", "nice")
    ]
    return {"screened": screened, "items": items}


def jd_note_lines(rates: dict) -> list[str]:
    n = rates["screened"]
    if n < 20:
        return []
    low = sorted(
        (i for i in rates["items"] if i["kind"] == "must" and i["met"] * 100 < 15 * n), key=lambda i: (i["met"], i["text"])
    )
    return [
        f'Sedikit CV yang memenuhi "{i["text"]}": {i["met"]} dari {n} yang dinilai ({i["pct"]}%). '
        "Kalau tidak mutlak, pertimbangkan menjadikannya nilai tambah."
        for i in low[:3]
    ]
