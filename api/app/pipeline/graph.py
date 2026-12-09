import logging
from datetime import datetime, timezone
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt

from app import calcom, confirm_token, db, email, fit, notify, storage, whatsapp, workshop
from app.ai import brief, evaluate, screening, usage
from app.ai.schemas import Checklist
from app.config import settings

log = logging.getLogger(__name__)

# Node names are a contract: later phases resume paused runs by them. Nodes that call interrupt() re-run from the
# top on resume, so they only read; every write lives in its own node.


class State(TypedDict):
    application_id: str
    action: str
    by: str | None
    step: str  # the paused step the last decision was made at
    rejected_from: str
    invite_error: str | None  # why the last invite email failed; None when it went out
    auto: bool  # the job's automatic path picked this candidate up after screening
    request: str | None  # the HR action's own key (runner.resume); None in runs paused before it existed


# The paused steps a candidate can be rejected from, and the stage Undo puts them back in.
REJECTABLE = {
    "hr_shortlist": "needs_review",
    # Undo returns to the step the thread pauses at again, so the stage matches it (the spec's needs_review would not).
    "wait_confirmation": "confirming",
    "hr_approve": "confirming",
    "wait_next_stage": "shortlisted",
    "wait_interview_booked": "interview_invited",
    "interview_decision": "interview_booked",
    "wait_offer_stage": "offer",
}


def _decision(value: dict) -> dict:
    d = interrupt(value)
    return {"action": d["action"], "by": d["by"], "step": value["step"], "request": d.get("request")}


async def screen_cv(state: State) -> None:
    app_id = state["application_id"]
    await db.set_stage(app_id, "screening")  # no-op on the first run; on a rescreen, recover_stuck can find it
    app = await db.get_application(app_id)
    checklist = Checklist.model_validate(app["checklist"])
    used = None  # tokens, only when the model was called
    try:
        data = await storage.download_cv(app["cv_path"])
    except Exception:
        log.exception("could not download the CV for application %s", app_id)
        outcome = screening.ScreenOutcome(None, "unreadable", "Could not read the stored file")
    else:
        with usage.tracked() as cb:
            outcome = await screening.screen_cv(data, app["cv_mime"], checklist)
        used = usage.totals(cb)
    await db.save_screen(app_id, outcome, settings.llm_model, checklist, used, app["job_checklist_version"])
    await db.set_stage(app_id, "needs_review")
    if workshop.enabled():  # practice mode: the Manager hands the stored result to the Penilai CV worker to summarise
        workshop.start_later("screening_saved", app_id)


def auto_contacts(inputs: dict) -> bool:
    """Who the automatic path may contact. ketat: Rekomendasi kuat only. longgar: also Perlu dicek, because a
    missing or unclear item is often only missing from the CV and the candidate's answers can settle it; never a CV
    that fails a must-have, could not be read, or that the AI suggests rejecting. Fit 100% still needs the strong lane."""
    if inputs["lane"] == "rekomendasi_kuat":
        return True
    return _perlu_dicek_contactable(inputs) and contact_hold(inputs) is None


def _perlu_dicek_contactable(inputs: dict) -> bool:
    """The rule for Perlu dicek before the score-based hold: longgar, read by the AI, and not a "reject" suggestion."""
    return (inputs.get("auto_level") == "longgar" and inputs["lane"] == "perlu_dicek"
            and not inputs.get("ai_error") and inputs.get("recommendation") != "reject")


def contact_hold(inputs: dict) -> str | None:
    """Why a Perlu dicek candidate waits for HR instead of being contacted; None when nothing holds them.
    An AI-inferred must-have not met always goes to HR first. The score gate applies once HR (or the AI's suggestion)
    has given the job a seniority; jobs without one keep the rule above."""
    screen = inputs.get("screen") or {}
    status = {r["item_id"]: r["status"] for r in screen.get("results") or []}
    if screen.get("is_cv") is False:
        return "Berkas ini bukan CV; minta kandidat mengirim CV"
    # 6 Dec 2026: nothing assessed (every must-have unknown, 0% of the weight) is never contacted, whatever the job's
    # settings: a job without a seniority has no score gate, and an empty file was contacted like any CV
    musts = [i["id"] for i in (inputs.get("checklist") or {}).get("items") or [] if i["kind"] == "must"]
    if not inputs.get("weight_coverage") and musts and all(status.get(m, "unknown") == "unknown" for m in musts):
        return "CV tidak berisi informasi yang bisa dinilai"
    for i in (inputs.get("checklist") or {}).get("items") or []:
        if i["kind"] == "must" and i.get("inferred") and status.get(i["id"]) == "not_met":
            return f"Syarat wajib disimpulkan AI belum terpenuhi: {i['text']}; HR perlu memastikan"
    if not inputs.get("seniority"):
        return None
    return evaluate.hold_reason(inputs.get("overall_score"), inputs.get("weight_coverage") or 0, screen.get("evaluation"),
                                evaluate.weights_for(inputs["seniority"], inputs.get("weights")),
                                inputs.get("contact_min_score", 60), inputs.get("contact_min_coverage", 60))


CV_ASKED = "Tidak dihubungi otomatis: Berkas ini bukan CV; kandidat sudah diminta mengirim CV, yang baru langsung dinilai ulang"


async def _ask_for_cv(application_id: str) -> None:
    """6 Dec 2026: screening found the file is not a CV, so the candidate is asked once for their CV on every channel
    they have. Their reply replaces the file and is screened again (main.keep_chat_cv). A failed send leaves it to HR."""
    if not await db.claim_cv_request(application_id):  # asked already: a re-run of this step, or an earlier screen
        return
    app = await db.get_application(application_id)
    text = notify.cv_request_text(app["candidate_name"], app["job_title"])
    subject = f"CV untuk lamaran {app['job_title']}"

    async def mail() -> None:
        await email.send_email([app["email"]], subject, text)
        await db.log_email("out", app["email"], text, application_id, subject=subject)
    try:
        why = await notify.reach(app, mail, text)
    except Exception as e:  # the screen itself is done: a failed request must not fail the run
        why = type(e).__name__
    if why:
        log.info("CV request for application %s not sent: %s", application_id, why)
        await db.unclaim_cv_request(application_id)
        return
    await db.set_decision_note(application_id, CV_ASKED)


async def auto_route(state: State) -> dict:
    """On a job with the automatic path on, a strong match is asked to confirm without HR's click.
    Contacting is not a decision against anyone; approving and inviting still need HR."""
    inputs = await db.fit_inputs(state["application_id"])
    if inputs and (inputs.get("screen") or {}).get("is_cv") is False:  # HR sees it on the board, automatic path or not
        await db.set_decision_note(state["application_id"], "Berkas ini bukan CV; minta kandidat mengirim CV")
    auto = bool(inputs and inputs["auto_advance"] and auto_contacts(inputs))
    # show the held note only when the evaluation hold is the one reason, so HR never reads a wrong one
    if inputs and inputs["auto_advance"] and not auto and _perlu_dicek_contactable(inputs) and (why := contact_hold(inputs)):
        await db.set_decision_note(state["application_id"], f"Tidak dihubungi otomatis: {why}")
    if inputs and (inputs.get("screen") or {}).get("is_cv") is False:
        await _ask_for_cv(state["application_id"])
    # step: where a failed send returns to, so HR gets the card as without the automatic path
    return {"auto": auto, "by": None, "step": "hr_shortlist"} if auto else {"auto": False}


async def hr_shortlist(state: State) -> dict:
    app = await db.get_application(state["application_id"])
    # rescreen: after an AI error, or when the CV was scored against an older checklist version
    outdated = app["checklist_version"] is not None and app["checklist_version"] < app["job_checklist_version"]
    # a screen without part scores is offered a rescreen by runner.allowed_actions, also for runs paused earlier
    allowed = ["shortlist", "reject"] + (["rescreen"] if app["ai_error"] or outdated else [])
    return _decision({"step": "hr_shortlist", "allowed": allowed})


async def request_confirmation(state: State) -> dict:
    """Asks the candidate to confirm interest, pay, place and start: a fresh link, earlier answers dropped."""
    app_id = state["application_id"]
    app = await db.get_application(app_id)
    token, hashed, expires = confirm_token.new_token()
    later = None if state["by"] else confirm_token.next_send_time(datetime.now(timezone.utc))
    if later and notify.reachable(app):  # the agent started it: hold it for sending hours
        await db.queue_confirmation(app_id, hashed, expires, later)
        await db.set_stage(app_id, "confirming", None)
        return {"invite_error": None}
    if not notify.reachable(app):  # paused anyway: HR adds a contact, then resends
        await db.open_confirmation(app_id, hashed, expires, sent=False)
        await db.set_stage(app_id, "confirming", state["by"])
        await db.set_contact_state(app_id, "unreachable")
        return {"invite_error": None}
    name, link = calcom.real_name(app), confirm_token.link(token)
    # shortcut: a crash between the send and the checkpoint resends the request on retry; harmless, like an invite
    error = await notify.reach(
        app,
        lambda: email.send_confirmation_request(app["email"], name, app["job_title"], app["location"], link, settings.confirm_link_days),
        notify.confirm_text(name, settings.company_name.strip(), app["job_title"], app["location"], link),
    )
    if error:  # nothing moves: back to the step HR acted at, and the API says why
        log.warning("confirmation request failed for application %s: %s", app_id, error)
        return {"invite_error": error}  # the old link and any answers stay as they were
    await db.open_confirmation(app_id, hashed, expires, sent=True)
    await db.set_stage(app_id, "confirming", state["by"])
    await db.set_contact_state(app_id, "sent")
    return {"invite_error": None}


async def wait_confirmation(state: State) -> dict:
    # answered / withdrawn come from the candidate's form, no_response from the hourly cron; the rest are HR's.
    return _decision({"step": "wait_confirmation", "allowed": ["answered", "withdrawn", "resend", "no_response", "reject"]})


async def mark_no_response(state: State) -> None:
    await db.set_contact_state(state["application_id"], "no_response")


NO_SLOTS = "Belum ada slot wawancara kosong untuk lowongan ini"


async def decide_after_answers(state: State) -> dict:
    """Decision order: code guardrails, then Fit 100%, then the agent, using the job's own
    information. Approved: Siap wawancara and the invite, with no HR click. Otherwise HR decides at hr_approve."""
    from app.ai import decide
    app_id = state["application_id"]
    app = await db.get_application(app_id)
    inputs = {**(await db.fit_inputs(app_id) or {}), "opted_out_at": app["opted_out_at"]}
    job = await db.get_job(str(app["job_id"]))
    d = await decide.decide(inputs, job, app["screen"])
    if d.by_ai:
        await db.record_ai_run("approve_decision", settings.llm_model, True, job_id=str(app["job_id"]),
                               output={"approve": d.approve, "reason": d.reason}, usage=d.used, application_id=app_id)
    await db.set_decision_note(app_id, f"{'Disahkan otomatis' if d.approve else 'Perlu keputusan HR'}: {d.reason}")
    return {"action": "approve_invite" if d.approve else "hold", "by": None}


async def hr_approve(state: State) -> dict:
    # A later change of the form only updates the answers; "not interested" there withdraws.
    # fit/missed describe the answers at pause time; the API re-checks them when HR clicks approve_invite.
    inputs = await db.fit_inputs(state["application_id"])
    missed = fit.missed(inputs["lane"], inputs["answer"], inputs) if inputs else ["interest"]
    return _decision({
        "step": "hr_approve", "allowed": ["approve", "approve_invite", "ask_again", "resend", "reject", "withdrawn"],
        "fit": not missed, "missed": missed,
    })


async def approve_ready(state: State) -> dict:
    """HR approved: the candidate is "Siap wawancara", the moment the business counts."""
    await db.mark_ready(state["application_id"], state["by"])
    await db.set_stage(state["application_id"], "shortlisted", state["by"])
    return {"step": "wait_next_stage"}  # a failed invite after "Setujui & undang" stays Siap wawancara


async def mark_withdrawn(state: State) -> None:
    await db.set_stage(state["application_id"], "withdrawn", state["by"])


async def wait_next_stage(state: State) -> dict:
    # A run paused here before Phase 2 keeps its stored ["reject"]; Reject then Undo re-pauses it with this list.
    return _decision({"step": "wait_next_stage", "allowed": ["reject", "invite"]})


async def send_interview_link(state: State) -> dict:
    app_id = state["application_id"]
    app = await db.get_application(app_id)
    # Decision 5 Dec 2026: candidates pick one of the job's slots by WhatsApp or email; no free slot = the invite waits
    # (Siap wawancara stays) and Beranda asks HR to add slots, which sends it (POST /jobs/{id}/slots).
    slots = await db.free_slots(str(app["job_id"]))
    if not slots:
        log.info("invite for application %s waits for interview slots", app_id)
        return {"invite_error": NO_SLOTS}
    name = ((app["screen"] or {}).get("contact") or {}).get("name") or ""
    name = name.strip() or app["candidate_name"]
    link = None  # the job's Cal.com page stays a second way to book, when it has one
    if app["interview_link"]:
        link = await workshop.run("invite_approved", app_id) if workshop.enabled() else None  # W9 worker, once
        if link is None:
            link = calcom.booking_link(app["interview_link"], app_id, name, app["email"])
            if workshop.enabled():
                await workshop.fallback(app_id, "link_undangan", True)
    request = state.get("request")
    if request and await db.invite_sent(app_id, request):
        error = None  # this action's invite already went out before a restart: never send it twice
    else:
        error = await notify.reach(
            app, lambda: email.send_interview_invite(app["email"], name, app["job_title"], slots, link),
            notify.invite_text(name, app["job_title"], slots, link),
        )
        if not error and request:
            # shortcut: a crash in the instant between the send and this row still resends once; the window is tiny
            await db.mark_invite_sent(app_id, request)
    if error:  # nothing moves: the run goes back to the step HR acted at, and the API says why
        log.warning("invite failed for application %s: %s", app_id, error)
        return {"invite_error": error}
    await db.set_stage(app_id, "interview_invited", state["by"])  # "Siap wawancara" is approve_ready's job now
    if workshop.enabled():
        await workshop.waiting_for_booking(app_id)
    return {"invite_error": None}


async def wait_interview_booked(state: State) -> dict:
    return _decision({"step": "wait_interview_booked", "allowed": ["resend", "reject", "booked"]})


async def interview_booked(state: State) -> None:
    await db.set_stage(state["application_id"], "interview_booked")  # by the Cal.com webhook, not a user


async def make_interview_brief(state: State) -> None:
    app_id = state["application_id"]
    # practice mode: the Penjadwal & Wawancara worker that waited since the invite continues; Manager is not run again
    made = await workshop.run("booking_saved", app_id) if workshop.enabled() else None
    by_worker = made is not None
    if made is None:
        try:
            made = await workshop.make_brief_tool(app_id)
        except Exception:
            if workshop.enabled():
                await workshop.fallback(app_id, "bahan_wawancara", False)
            raise
    outcome, used = made
    await db.save_brief(app_id, outcome, settings.llm_model, used)
    if workshop.enabled():  # success only once questions are stored
        ok = outcome.brief is not None
        if by_worker:
            await workshop.done(app_id, "bahan_wawancara", ok)
        else:
            await workshop.fallback(app_id, "bahan_wawancara", ok)


async def send_brief_email(state: State) -> None:
    app_id = state["application_id"]
    app = await db.get_application(app_id)
    interview = await db.latest_interview(app_id)
    when = calcom.format_when(interview["start_at"]) if interview else "segera"
    name, title = calcom.candidate_name(app), app["job_title"]
    url = f"{settings.web_origin}/applications/{app_id}/brief"
    last = (
        f"Bahan wawancara dari AI gagal dibuat. Buka halamannya untuk mencoba lagi: {url}"
        if app["brief_error"]
        else f"Buka bahan wawancara: {url}"
    )
    # shortcut: a crash between the send and the checkpoint resends this email on retry; harmless for a heads-up
    await email.send_staff_email(
        f"Bahan wawancara siap: {name}, {title}", f"{name} memesan jadwal wawancara {title} pada {when} (WIB).\n\n{last}"
    )


async def interview_decision(state: State) -> dict:
    app = await db.get_application(state["application_id"])
    allowed = ["offer", "reject", "resend"] + (["rebrief"] if app["brief_error"] else [])
    return _decision({"step": "interview_decision", "allowed": allowed})


async def offer_chosen(state: State) -> None:
    await db.set_stage(state["application_id"], "offer", state["by"])


async def wait_offer_stage(state: State) -> dict:
    return _decision({"step": "wait_offer_stage", "allowed": ["reject"]})


async def mark_rejected(state: State) -> dict:
    await db.set_stage(state["application_id"], "rejected_pending", state["by"])
    return {"rejected_from": state["step"]}


async def rejected_hold(state: State) -> dict:
    return _decision({"step": "rejected_hold", "allowed": ["undo", "notify"]})


async def unreject(state: State) -> None:
    await db.set_stage(state["application_id"], REJECTABLE[state["rejected_from"]], state["by"])


async def send_rejection(state: State) -> None:
    app_id = state["application_id"]
    app = await db.get_application(app_id)
    if app["rejection_sent_at"] is None:  # a retried run must not send twice
        told = False
        if app["opted_out_at"]:
            pass  # they asked us not to write: closed without a message
        elif email.is_valid_address(app["email"]):
            await email.send_rejection_email(app["email"], app["job_title"])
            told = True
        elif notify.can_whatsapp(app):  # no email, but a WhatsApp number is available; a failure stays retryable
            await whatsapp.send_text(app["phone_e164"], notify.rejection_text(calcom.real_name(app), app["job_title"]), app_id)
            told = True
        if told:
            await db.mark_rejection_sent(app_id)
            if app["contact_state"] == "unreachable":  # a contact was added before a retry: they were told after all
                await db.set_contact_state(app_id, None)
        else:  # no way to tell them: closed anyway, so they don't wait in "to notify" forever
            await db.set_contact_state(app_id, "unreachable")
    await db.set_stage(app_id, "rejected", state["by"])


def build_graph(checkpointer) -> CompiledStateGraph:
    g = StateGraph(State)
    for node in (screen_cv, auto_route, hr_shortlist, request_confirmation, wait_confirmation, mark_no_response, decide_after_answers, hr_approve,
                 approve_ready, mark_withdrawn, wait_next_stage, send_interview_link, wait_interview_booked,
                 interview_booked, make_interview_brief, send_brief_email, interview_decision, offer_chosen, wait_offer_stage, mark_rejected,
                 rejected_hold, unreject, send_rejection):
        g.add_node(node)  # the function name is the node name
    g.add_edge(START, "screen_cv")
    g.add_edge("screen_cv", "auto_route")
    g.add_conditional_edges("auto_route", lambda s: "request_confirmation" if s["auto"] else "hr_shortlist",
                            ["request_confirmation", "hr_shortlist"])
    g.add_conditional_edges(
        "hr_shortlist", lambda s: s["action"],
        # "shortlist" is the old key a paused run may still send: it now asks the candidate first.
        {"shortlist": "request_confirmation", "confirm": "request_confirmation", "reject": "mark_rejected", "rescreen": "screen_cv"},
    )
    g.add_conditional_edges(
        "request_confirmation", lambda s: s["step"] if s["invite_error"] else "wait_confirmation",
        ["hr_shortlist", "wait_confirmation", "hr_approve"],
    )
    g.add_conditional_edges(
        "wait_confirmation", lambda s: s["action"],
        {"answered": "decide_after_answers", "withdrawn": "mark_withdrawn", "resend": "request_confirmation",
         "no_response": "mark_no_response", "reject": "mark_rejected"},
    )
    g.add_edge("mark_no_response", "wait_confirmation")
    g.add_conditional_edges("decide_after_answers", lambda s: "approve_ready" if s["action"] == "approve_invite" else "hr_approve",
                            ["approve_ready", "hr_approve"])
    g.add_conditional_edges(
        "hr_approve", lambda s: s["action"],
        {"approve": "approve_ready", "approve_invite": "approve_ready", "ask_again": "request_confirmation",
         "resend": "request_confirmation",
         "reject": "mark_rejected", "withdrawn": "mark_withdrawn"},
    )
    g.add_conditional_edges("approve_ready", lambda s: "send_interview_link" if s["action"] == "approve_invite" else "wait_next_stage",
                            ["send_interview_link", "wait_next_stage"])
    g.add_edge("mark_withdrawn", END)
    g.add_conditional_edges(
        "wait_next_stage", lambda s: s["action"], {"reject": "mark_rejected", "invite": "send_interview_link"}
    )
    g.add_conditional_edges(
        "send_interview_link", lambda s: s["step"] if s["invite_error"] else "wait_interview_booked",
        ["hr_shortlist", "wait_next_stage", "wait_interview_booked", "interview_decision"],
    )
    g.add_conditional_edges(
        "wait_interview_booked", lambda s: s["action"],
        {"resend": "send_interview_link", "reject": "mark_rejected", "booked": "interview_booked"},
    )
    g.add_edge("interview_booked", "make_interview_brief")
    g.add_edge("make_interview_brief", "send_brief_email")
    g.add_edge("send_brief_email", "interview_decision")
    g.add_conditional_edges(
        "interview_decision", lambda s: s["action"],
        {"offer": "offer_chosen", "reject": "mark_rejected", "resend": "send_interview_link", "rebrief": "make_interview_brief"},
    )
    g.add_edge("offer_chosen", "wait_offer_stage")
    g.add_conditional_edges("wait_offer_stage", lambda s: s["action"], {"reject": "mark_rejected"})
    g.add_edge("mark_rejected", "rejected_hold")
    g.add_conditional_edges("rejected_hold", lambda s: s["action"], {"undo": "unreject", "notify": "send_rejection"})
    g.add_conditional_edges("unreject", lambda s: s["rejected_from"], list(REJECTABLE))
    g.add_edge("send_rejection", END)
    return g.compile(checkpointer=checkpointer)
