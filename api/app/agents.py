"""The "Tim Agent" page. Read-only, counted from tables that already exist; no AI involved.
Two built-in agents: Agent HR (Koordinator Rekrutmen: morning run and chat) and Agent Kandidat (Penghubung Kandidat:
WhatsApp and email). Penilai CV, Penjadwal and Laporan are tools; tool steps are never attributed to an agent."""
from datetime import date, datetime, time, timedelta

from app import activity, db, whatsapp, workshop
from app.config import settings
from app.reports.render import WIB


def _span(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), WIB)
    return start, start + timedelta(days=1)


async def status(day: date) -> dict:
    span = _span(day)
    async with db.pool.connection() as conn:
        async def n(sql: str, args: tuple = ()) -> int:
            return (await (await conn.execute(sql, args)).fetchone())["n"]

        run = await (await conn.execute(
            "select status, started_at, finished_at from agent_runs where run_date = %s", (day,))).fetchone()
        hr = {
            "run": run,
            # same definition as Log kerja hari ini: every card made today, by the morning run or by chat
            "cards_today": await n("select count(*) as n from pending_actions where created_at >= %s and created_at < %s", span),
            "waiting": await n("select count(*) as n from pending_actions where status = 'pending'"),
            "scheduled": bool(settings.cron_secret),  # no cron secret: nothing outside calls the 06.30 run
        }
        kandidat = {
            "active": await n(
                "select count(distinct a.id) as n from applications a where a.stage = 'confirming' and ("
                "exists (select 1 from whatsapp_messages w where w.application_id = a.id and w.direction = 'in' and w.at > now() - interval '24 hours') "
                "or exists (select 1 from email_messages e where e.application_id = a.id and e.direction = 'in' and e.verified and e.at > now() - interval '24 hours'))"),
            "contacted": await n("select count(*) as n from confirmations where sent_at >= %s and sent_at < %s", span),
            "answered": await n("select count(*) as n from confirmations where responded_at >= %s and responded_at < %s", span),
            "to_hr": await n("select count(*) as n from confirmations where wants_hr and responded_at >= %s and responded_at < %s", span),
            "not_replied": await n(
                "select count(*) as n from confirmations c join applications a on a.id = c.application_id "
                "where a.stage = 'confirming' and c.sent_at is not null and c.responded_at is null"),
            "queued": await n(
                "select count(*) as n from confirmations c join applications a on a.id = c.application_id "
                "where a.stage = 'confirming' and c.sent_at is null and c.send_after is not null"),
            "next_reminder": (await (await conn.execute(
                "select min(c.sent_at) + make_interval(days => %s) as at from confirmations c "
                "join applications a on a.id = c.application_id where a.stage = 'confirming' and c.sent_at is not null "
                "and c.responded_at is null and not exists (select 1 from reminders r where r.application_id = c.application_id "
                "and r.stage = 'confirming')", (settings.confirm_reminder_days,))).fetchone())["at"],
            "whatsapp_on": whatsapp.configured(),
        }
    practice = await _workshop() if workshop.enabled() else None
    tools = {r["role"]: r["lines"] for r in (await activity.today(datetime.combine(day, time(12), WIB)))["roles"]}
    return {
        "date": day.isoformat(),
        "rerun": settings.daily_rerun,
        "hr": hr,
        "kandidat": kandidat,
        "tools": {"penilai": tools[activity.PENILAI][0], "penjadwal": tools[activity.PENJADWAL][:2]},
        "workshop": practice,
    }


async def _workshop() -> dict:
    """Each worker's latest task and the Manager's recent delegations, from the practice tables only."""
    async with db.pool.connection() as conn:
        latest = await (await conn.execute(
            "select distinct on (t.worker) t.worker, t.task, t.status, t.fallback, t.updated_at, coalesce(c.name, a.cv_filename) as candidate "
            "from workshop_agent_tasks t join applications a on a.id = t.application_id left join candidates c on c.id = a.candidate_id "
            "order by t.worker, t.updated_at desc")).fetchall()
        events = await (await conn.execute(
            "select e.at, e.actor, e.kind, e.summary, t.worker, coalesce(c.name, a.cv_filename) as candidate, a.id as application_id "
            "from workshop_agent_events e join workshop_agent_tasks t on t.id = e.task_id "
            "join applications a on a.id = t.application_id left join candidates c on c.id = a.candidate_id "
            "order by e.at desc, e.id desc limit 15")).fetchall()
    workers = {r["worker"]: {"task": workshop.TASK_TEXT[r["task"]], "status": r["status"], "fallback": r["fallback"],
                             "candidate": r["candidate"], "at": r["updated_at"].isoformat()} for r in latest}
    return {"workers": workers, "events": [{**e, "at": e["at"].isoformat(), "application_id": str(e["application_id"]),
                                            "worker": workshop.WORKER_TEXT[e["worker"]]} for e in events]}


async def steps(who: str, day: date) -> list[dict]:
    """[{at, text, candidate, job}] newest first: only what that agent did itself."""
    span = _span(day)
    out: list[dict] = []
    async with db.pool.connection() as conn:
        if who == "hr":
            run = await (await conn.execute(
                "select status, started_at, finished_at from agent_runs where run_date = %s", (day,))).fetchone()
            if run:
                out.append({"at": run["started_at"], "text": "Memulai cek pagi", "candidate": None, "job": None})
                if run["finished_at"]:
                    text = "Cek pagi selesai" if run["status"] == "done" else "Cek pagi gagal"
                    out.append({"at": run["finished_at"], "text": text, "candidate": None, "job": None})
            for c in await (await conn.execute(
                    "select summary, created_at, agent_run_date is not null as morning from pending_actions "
                    "where created_at >= %s and created_at < %s", span)).fetchall():
                out.append({"at": c["created_at"], "text": f"Menyiapkan kartu ({'cek pagi' if c['morning'] else 'chat'}): {c['summary']}",
                            "candidate": None, "job": None})
        else:
            base = ("select x.at, a.id as application_id, coalesce(c.name, a.cv_filename) as candidate, j.title as job {extra} from {src} "
                    "join applications a on a.id = x.application_id join jobs j on j.id = a.job_id "
                    "left join candidates c on c.id = a.candidate_id where x.at >= %s and x.at < %s {where}")
            queries = (
                ("Menghubungi kandidat", "(select application_id, sent_at as at from confirmations) x", "", ""),
                ("Mengirim pengingat konfirmasi", "(select application_id, sent_at as at from reminders where stage = 'confirming') x", "", ""),
                ("Membalas pesan kandidat", "(select application_id, at from whatsapp_messages where direction = 'out' "
                 "union all select application_id, at from email_messages where direction = 'out') x", "", "and x.application_id is not null"),
                ("Mencatat jawaban kandidat", "(select application_id, responded_at as at, wants_hr from confirmations) x", ", x.wants_hr", ""),
            )
            for text, src, extra, where in queries:
                for r in await (await conn.execute(base.format(extra=extra, src=src, where=where), span)).fetchall():
                    out.append({"at": r["at"], "text": "Meneruskan ke HR" if r.get("wants_hr") else text,
                                "candidate": r["candidate"], "job": r["job"], "application_id": str(r["application_id"])})
            for r in await (await conn.execute(
                    "select c.opted_out_at as at, c.name as candidate from candidates c "
                    "where c.opted_out_at >= %s and c.opted_out_at < %s", span)).fetchall():
                out.append({"at": r["at"], "text": "Mencatat STOP, tidak menghubungi lagi", "candidate": r["candidate"], "job": None})
    out.sort(key=lambda s: s["at"], reverse=True)
    for s in out:
        s["at"] = s["at"].isoformat()
    return out
