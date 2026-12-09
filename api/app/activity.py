"""Who did what: the trail of one candidate and today's log, each step labelled with its role. Built only from
what is already recorded (stage_events, confirmations, WhatsApp messages, reminders, interviews, ai_runs, cards,
the morning run); no table of its own. Two roles are agents: Agent HR (cek pagi and chat) and Agent Kandidat
(WhatsApp and email). Penilai CV and Penjadwal are tools, labelled but never called agents."""
from datetime import datetime, time, timedelta

from app import db, fit, workshop
from app.reports.render import WIB

PENILAI, PENGHUBUNG, PENJADWAL, KOORDINATOR, HR = "Penilai CV", "Agent Kandidat", "Penjadwal", "Agent HR", "HR"
LANE = {"rekomendasi_kuat": "Rekomendasi kuat", "perlu_dicek": "Perlu dicek", "belum_memenuhi": "Belum memenuhi syarat wajib"}


def _jt(n: int) -> str:
    return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def _pay(c: dict) -> str:
    if c.get("salary_min") is None:
        return {"negotiable": "nego", "minimum_wage": "UMR"}.get(c.get("salary_kind") or "", c.get("salary_raw") or "belum jelas")
    if c.get("salary_max") and c["salary_max"] != c["salary_min"]:
        return f"{_jt(c['salary_min'])}–{_jt(c['salary_max'])} jt"
    return f"{_jt(c['salary_min'])} jt"


async def trail(application_id: str) -> list[dict] | None:
    """[{role, text, at}] oldest first, ending with what the candidate waits for now (at null)."""
    async with db.pool.connection() as conn:
        app = await (await conn.execute(
            "select a.id, a.stage, a.lane, a.ai_error, a.contact_state, a.candidate_id, a.decision_note, c.phone_e164, j.salary_max, j.location, "
            "j.interview_link from applications a join jobs j on j.id = a.job_id left join candidates c on c.id = a.candidate_id "
            "where a.id = %s", (application_id,))).fetchone()
        if app is None:
            return None
        events = await (await conn.execute(
            "select from_stage, to_stage, by_user, at from stage_events where application_id = %s order by at, id",
            (application_id,))).fetchall()
        conf = await (await conn.execute(
            "select * from confirmations where application_id = %s", (application_id,))).fetchone()
        wa = await (await conn.execute(
            "select direction, at from whatsapp_messages where application_id = %s order by at, id", (application_id,))).fetchall()
        reminders = await (await conn.execute(
            "select stage, sent_at from reminders where application_id = %s", (application_id,))).fetchall()
        interview = await (await conn.execute(
            "select start_at, status, calcom_uid from interviews where application_id = %s order by created_at desc limit 1",
            (application_id,))).fetchone()
        briefs = await (await conn.execute(
            "select at from ai_runs where application_id = %s and step = 'brief' and ok order by at", (application_id,))).fetchall()
        cards = await (await conn.execute(
            "select summary, created_at, agent_run_date is not null as morning from pending_actions "
            "where payload->'items' @> jsonb_build_array(jsonb_build_object('id', %s::text)) order by created_at",
            (str(application_id),))).fetchall()

    steps: list[dict] = []
    add = lambda role, text, at: steps.append({"role": role, "text": text, "at": at})  # noqa: E731
    for e in events:
        to, by = e["to_stage"], e["by_user"]
        if to == "needs_review" and e["from_stage"] == "screening":
            # shortcut: shows the current lane, not the lane at that screening; fine until rescreens change lanes often
            add(PENILAI, "CV gagal dinilai, Perlu dicek" if app["ai_error"] else f"dinilai, {LANE.get(app['lane'] or '', 'Perlu dicek')}", e["at"])
        elif to == "confirming" and e["from_stage"] == "needs_review":
            if by:
                add(HR, "mengirim form konfirmasi", e["at"])
            elif app["contact_state"] == "unreachable":
                add(PENGHUBUNG, "tidak ada kontak untuk dihubungi", e["at"])
            elif not (conf and conf["sent_at"] and conf["sent_at"] - e["at"] < timedelta(minutes=1)):
                add(PENGHUBUNG, "pesan diantrikan sampai jam kirim", e["at"])  # sent at once: the "dihubungi" step covers it
        elif to == "shortlisted":
            # decision 5 Dec 2026: without HR the agent approved, and its reason is the note
            if by:
                add(HR, "menyetujui: Siap wawancara", e["at"])
            else:
                add(KOORDINATOR, app["decision_note"] or "Disahkan otomatis", e["at"])
        elif to == "interview_invited":
            add(PENJADWAL, "mengirim undangan wawancara", e["at"])
        elif to == "interview_booked":
            when = interview["start_at"].astimezone(WIB) if interview else None
            text = f"wawancara terjadwal {when:%d/%m %H.%M}" if when else "wawancara terjadwal"
            by_chat = interview and (interview["calcom_uid"] or "").startswith("slot-")  # picked a slot by WA or email
            add(PENGHUBUNG if by_chat else PENJADWAL, f"kandidat memilih jadwal lewat chat, {text}" if by_chat else text, e["at"])
        elif to == "rejected_pending" and by:
            add(HR, "menolak", e["at"])
        elif to == "withdrawn":
            add(HR if by else PENGHUBUNG, "kandidat mundur", e["at"])
    if conf and conf["sent_at"]:
        channel = "WA" if any(w["direction"] == "out" for w in wa) else "email"
        # the email goes out a moment before the stage event is written: never list it before that step
        asked = [e["at"] for e in events if e["to_stage"] == "confirming"]
        add(PENGHUBUNG, f"dihubungi via {channel}", max([conf["sent_at"], *asked[:1]]))
    for r in reminders:
        add(PENGHUBUNG if r["stage"] == "confirming" else PENJADWAL,
            "mengirim pengingat form konfirmasi" if r["stage"] == "confirming" else "mengirim pengingat jadwal", r["sent_at"])
    if wa and any(w["direction"] == "in" for w in wa):
        last_in = max(w["at"] for w in wa if w["direction"] == "in")
        add(PENGHUBUNG, f"bercakap via WA ({len(wa)} pesan)", last_in)
    if conf and conf["responded_at"]:
        if conf["interest"] is False:
            add(PENGHUBUNG, "kandidat tidak berminat", conf["responded_at"])
        else:
            add(PENGHUBUNG, f"menjawab gaji {_pay(conf)}", conf["responded_at"])
            missed = fit.missed(app["lane"], conf, app)
            add("Cocok 100%", "ya" if not missed else "belum", conf["responded_at"])
            if (app["decision_note"] or "").startswith("Perlu keputusan HR"):
                add(KOORDINATOR, app["decision_note"], conf["responded_at"])
    for b in briefs:
        add(PENJADWAL, "bahan wawancara dikirim ke HR", b["at"])
    for c in cards:
        add(KOORDINATOR, f"{'cek pagi' if c['morning'] else 'chat'}: {c['summary']}", c["created_at"])
    if workshop.enabled():  # W9 practice: the Manager's delegations and the workers' steps, labelled as such
        async with db.pool.connection() as conn:
            for e in await (await conn.execute(
                    "select e.actor, e.kind, e.summary, e.at, t.worker from workshop_agent_events e "
                    "join workshop_agent_tasks t on t.id = e.task_id where t.application_id = %s order by e.at, e.id",
                    (application_id,))).fetchall():
                role = "Manager" if e["actor"] == "manager" else workshop.WORKER_TEXT[e["worker"]] if e["actor"] == "worker" else "Cadangan"
                add(role, e["summary"] or e["kind"], e["at"])
    steps.sort(key=lambda s: s["at"])
    waiting = {
        "needs_review": "menunggu tinjauan Anda",
        "confirming": "menunggu persetujuan Anda" if conf and conf["responded_at"] else "menunggu jawaban kandidat",
        "shortlisted": "menunggu undangan dikirim",
        "interview_invited": "menunggu kandidat pilih jadwal",
        "rejected_pending": "menunggu kabar penolakan dikirim",
    }.get(app["stage"])
    if waiting:
        steps.append({"role": None, "text": waiting, "at": None})
    for s in steps:
        s["at"] = s["at"].isoformat() if s["at"] else None
    return steps


async def today(now: datetime | None = None) -> dict:
    """Today's work (WIB) per role, counted from the database."""
    local = (now or datetime.now(WIB)).astimezone(WIB)
    start = datetime.combine(local.date(), time(0), WIB)
    span = (start, start + timedelta(days=1))
    async with db.pool.connection() as conn:
        async def one(sql: str, *extra) -> int:
            return (await (await conn.execute(sql, (*span, *extra))).fetchone())["n"]

        screened = await one("select count(distinct application_id) as n from ai_runs where step = 'screen_cv' and ok "
                             "and at >= %s and at < %s")
        strong = await one(
            "select count(distinct a.id) as n from ai_runs r join applications a on a.id = r.application_id "
            "where r.step = 'screen_cv' and r.ok and r.at >= %s and r.at < %s and a.lane = 'rekomendasi_kuat'")
        contacted = await one("select count(*) as n from confirmations where sent_at >= %s and sent_at < %s")
        answered = await one("select count(*) as n from confirmations where responded_at >= %s and responded_at < %s")
        wa_in = await one("select count(*) as n from whatsapp_messages where direction = 'in' and at >= %s and at < %s")
        wa_out = await one("select count(*) as n from whatsapp_messages where direction = 'out' and at >= %s and at < %s")
        invited = await one("select count(*) as n from stage_events where to_stage = 'interview_invited' and at >= %s and at < %s")
        booked = await one("select count(*) as n from stage_events where to_stage = 'interview_booked' and at >= %s and at < %s")
        reminded = await one("select count(*) as n from reminders where sent_at >= %s and sent_at < %s")
        cards = await one("select count(*) as n from pending_actions where created_at >= %s and created_at < %s")
        run = await (await conn.execute("select status from agent_runs where run_date = %s", (local.date(),))).fetchone()
    run_text = {"done": "cek pagi selesai", "running": "cek pagi berjalan", "failed": "cek pagi tidak selesai"}.get(
        run["status"] if run else "", "cek pagi belum berjalan")
    return {
        "date": local.date().isoformat(),
        "roles": [
            {"role": PENILAI, "lines": [f"{screened} CV dinilai", f"{strong} rekomendasi kuat"]},
            {"role": PENGHUBUNG, "lines": [f"{contacted} kandidat dihubungi", f"{answered} jawaban masuk",
                                          f"{wa_in} pesan WA masuk, {wa_out} terkirim"]},
            {"role": PENJADWAL, "lines": [f"{invited} undangan wawancara", f"{booked} wawancara terjadwal",
                                         f"{reminded} pengingat terkirim"]},
            {"role": KOORDINATOR, "lines": [run_text, f"{cards} kartu disiapkan untuk HR"]},
        ],
    }
