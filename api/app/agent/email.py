"""The 07:00 morning email to HR: the run's summary, what waits on them, the cards, the reminders, the attention PDF."""
import asyncio
import logging
from datetime import date

from app import db
from app.chat import actions
from app.config import settings
from app.email import EmailError, send_email
from app.reports import cost, data, render

log = logging.getLogger(__name__)

MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
NOT_YET = "Kerja pagi belum berjalan hari ini."
UNFINISHED = "Kerja pagi tadi tidak selesai. Angka di bawah tetap terbaru."
STUCK_LABELS = (("review", "Perlu ditinjau"), ("not_booked", "Belum memesan jadwal"), ("decision", "Menunggu keputusan"), ("to_notify", "Untuk diberi kabar"))


async def _reminders_since_last_email(today: date) -> list[dict]:
    """Since the previous sent email started, so Monday's email has the weekend's reminders; 24 hours if there is none."""
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select a.cv_filename, c.name as candidate_name, jsonb_build_object('contact', a.screen->'contact') as screen, "
            "j.title as job_title from reminders r join applications a on a.id = r.application_id "
            "join jobs j on j.id = a.job_id left join candidates c on c.id = a.candidate_id "
            "where r.sent_at > coalesce((select max(started_at) from daily_emails where status = 'sent' and run_date < %s), "
            "now() - interval '24 hours') order by r.sent_at",
            (today,),
        )
        return await cur.fetchall()


async def compose(today: date) -> tuple[str, str, list[dict]]:
    from app.calcom import candidate_name  # calcom imports db and email: keep this module's imports light

    async with db.pool.connection() as conn:
        run = await (await conn.execute("select status, summary from agent_runs where run_date = %s", (today,))).fetchone()
    report = await data.attention()
    pending = sum(c["status"] == "pending" for c in await actions.morning_cards(today))
    reminders = await _reminders_since_last_email(today)
    notes = [
        line
        for job in report["jobs"]
        for line in [f'{job["title"]}: {n}' for n in data.jd_note_lines(await data.pass_rates(job["job_id"]))]
    ]
    pdf = await asyncio.to_thread(render.to_pdf, "attention", report)

    from app import fit  # light import, as above

    fit_now = sum(not fit.missed(r["lane"], r["answer"], r) for r in await db.fit_waiting())
    stuck_total = sum(len(items) for job in report["jobs"] for items in job["stuck"].values())
    n = stuck_total + pending + fit_now
    what = "tidak ada yang menunggu Anda" if n == 0 else f"{n} hal menunggu keputusan Anda"
    subject = f"Pagi ini: {what} ({today.day} {MONTHS[today.month - 1]} {today.year})"

    sections = []
    if run is None:
        sections.append(NOT_YET)
    elif run["status"] == "done":
        sections.append(f'Saran AI\n{run["summary"]}')
    else:
        sections.append(UNFINISHED)

    if fit_now:
        sections.append(f"Fit 100%\n{fit_now} kandidat fit 100% menunggu persetujuan Anda: Setujui & undang di papan lowongan.")

    waiting = []
    for job in report["jobs"]:
        lines = [
            f'  {label}: {", ".join(f"{i["name"]} ({i["days"]} hari)" for i in job["stuck"][key])}'
            for key, label in STUCK_LABELS
            if job["stuck"][key]
        ]
        if lines:
            waiting.append("\n".join([job["title"], *lines]))
    sections.append("Perlu keputusan Anda\n" + ("\n\n".join(waiting) if waiting else "Tidak ada yang tertahan."))
    if pending:
        sections.append(f"Kartu dari kerja pagi menunggu persetujuan Anda: {pending}. Buka {settings.web_origin}/")
    sections.append(
        "Pengingat terkirim sejak kemarin\n"
        + ("\n".join(f'  {candidate_name(r)}, {r["job_title"]}' for r in reminders) if reminders else "Tidak ada.")
    )
    costs = [f'  {job["title"]}: {cost.cost_line(job["ai_cost"])}' for job in report["jobs"] if job["ai_cost"]["usd"]]
    if costs:
        sections.append("Biaya AI per lowongan\n" + "\n".join(costs))
    sections.append("Catatan checklist\n" + ("\n".join(notes) if notes else "Tidak ada yang perlu ditandai."))
    return subject, "\n\n".join(sections), [{"filename": render.filename("attention", report, "pdf"), "content": pdf}]


async def send_daily(today: date) -> dict:
    async with db.pool.connection() as conn:
        claimed = await (
            await conn.execute("insert into daily_emails (run_date) values (%s) on conflict do nothing returning run_date", (today,))
        ).fetchone()
    if not claimed:
        return {"status": "skipped"}
    recipients = 0
    try:
        to = await db.staff_emails()
        if not to:
            raise EmailError("No HR users to send to")
        subject, body, attachments = await compose(today)
        await send_email(to, subject, body, reply_to=False, attachments=attachments)
        status, recipients, error = "sent", len(to), None
    except Exception as e:
        # the type only for anything but EmailError: the message may hold candidate text
        status, error = "failed", str(e)[:300] if isinstance(e, EmailError) else type(e).__name__
        log.error("morning email for %s failed: %s", today, error)
    async with db.pool.connection() as conn:
        await conn.execute(
            "update daily_emails set status = %s, recipients = %s, error = %s, finished_at = now() where run_date = %s",
            (status, recipients, error, today),
        )
    return {"status": status, **({"recipients": recipients} if status == "sent" else {"error": error})}
