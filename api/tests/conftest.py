import asyncio
import uuid
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import httpx
import psycopg
import pytest
import pytest_asyncio
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.language_models.chat_models import agenerate_from_stream
from langchain_core.outputs import ChatGenerationChunk

from app import db, email, storage
from app.ai import brief, screening
from app.ai.schemas import (
    PARTS, BriefQuestion, Checklist, ChecklistItem, Contact, CvScreen, Evaluation, InterviewBrief, ItemResult, PartScore, Profile,
)
from app.ai.screening import ScreenOutcome
from app.auth import User, current_user, supabase
from app.chat import agent as chat_agent
from app.config import settings
from app.main import app, checkpointer
from app.pipeline import runner

TRUNCATE_TABLES = [
    "applications", "stage_events", "ai_runs", "candidates", "jobs", "interviews", "reminders", "calcom_events",
    "agent_runs", "daily_emails", "chat_sessions", "pending_actions", "app_settings", "chat_cvs", "checkpoints", "checkpoint_blobs", "checkpoint_writes",
    "candidate_login_codes", "candidate_passwords", "candidate_sessions", "email_messages",
]


def _wipe():
    if urlparse(settings.database_url).hostname not in ("127.0.0.1", "localhost"):
        pytest.exit("refusing to wipe a non-local database")
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        # The LangGraph tables only exist once the checkpointer has run setup().
        existing = [t for t in TRUNCATE_TABLES if conn.execute("select to_regclass(%s)", (f"public.{t}",)).fetchone()[0]]
        conn.execute(f"truncate {', '.join(existing)} cascade")


@pytest.fixture(autouse=True)
def clean_db():
    _wipe()


@pytest.fixture(autouse=True)
def no_real_apply_agent(monkeypatch):
    """The CV-by-chat agent (app.chat_apply) never calls a real model in tests: by default it is unavailable, so a
    stranger gets the careers-page reply as before. Tests about it set its turns themselves."""
    from app import chat_apply

    async def unavailable(jobs, pending, history, channel, **_):
        return None, None
    monkeypatch.setattr(chat_apply, "_apply_turn", unavailable)

    async def no_profile(data, mime):
        return None, None
    monkeypatch.setattr(chat_apply, "_read_profile", no_profile)

    async def a_cv(data, mime):  # the "is this a CV?" check: every test file is one unless a test says otherwise
        return True
    monkeypatch.setattr(chat_apply, "looks_like_cv", a_cv)


@pytest.fixture(autouse=True)
def no_card_notice(monkeypatch):
    """After Jalankan / Abaikan the agent answers in the background (chat.routes._tell_agent); tests that script the
    model would see that turn take their next answers, so it is off unless a test turns it on (test_chat_new_tools)."""
    from app.chat import routes

    async def off(*_a, **_k):
        return None
    monkeypatch.setattr(routes, "_tell_agent", off)


@pytest.fixture(autouse=True)
def no_real_decision(monkeypatch):
    """The approval agent (app.ai.decide) never calls a real model in tests: by default it can't decide, so the
    candidate waits for HR as before. Tests about it replace decide.structured themselves."""
    from app.ai import decide

    def refuse(_schema):
        raise RuntimeError("no model in tests")
    monkeypatch.setattr(decide, "structured", refuse)


@pytest.fixture(autouse=True)
def no_real_email(monkeypatch):
    # api/.env may hold a live Resend key and a test inbox; tests never send for real
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "smtp_host", "")
    import app.email as email_mod
    monkeypatch.setattr(email_mod, "_no_sender", lambda: None)  # tests that check it restore the real one
    monkeypatch.setattr(settings, "email_redirect_to", "")
    monkeypatch.setattr(settings, "openwa_url", "")  # api/.env may turn WhatsApp on; tests that need it set it themselves
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", "")  # the webhook's sender filter: as an empty .env has it
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", False)
    monkeypatch.setattr(settings, "whatsapp_delay_between_messages_ms", 0)  # pacing has its own unit tests
    import app.whatsapp as whatsapp_mod
    monkeypatch.setattr(whatsapp_mod, "_last_send_at", None)
    monkeypatch.setattr(settings, "mcp_cv_url", "")  # api/.env may point at a real CV portal
    monkeypatch.setattr(settings, "mcp_cv_email", "")
    monkeypatch.setattr(settings, "email_reply_to", "")
    monkeypatch.setattr(settings, "email_webhook_secret", "")
    monkeypatch.setattr(settings, "calcom_api_key", "")  # never create Cal.com pages from a test
    monkeypatch.setattr(settings, "test_wa_number", "")  # never message HR's own phone from a test
    monkeypatch.setattr(settings, "demo_stop_at_interview", False)  # tests cover the full flow; test_demo_stop checks the flag
    # Sending hours: tests run at any hour; tests that verify the window set it back to range(0)
    import app.confirm_token as confirm_token_mod
    import app.main as main_mod
    monkeypatch.setattr(main_mod, "SEND_HOURS", range(24))
    monkeypatch.setattr(main_mod, "ANSWER_RETRY_WAITS", (0, 0))  # a failed answer retries at once
    monkeypatch.setattr(confirm_token_mod, "SEND_HOURS", range(24))


@pytest_asyncio.fixture
async def db_pool():
    # ASGITransport does not run the app lifespan, so open the pool here (per test, per event loop).
    await db.open_pool()
    yield
    await db.close_pool()


@pytest_asyncio.fixture
async def client(db_pool):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


def evaluation(score: int | None = 4, evidence: str = "Menguasai Excel", state: str = "relevant", **scores) -> Evaluation:
    """A valid part evaluation: every part at `score`, unless named in `scores` (part=score or None)."""
    parts = []
    for p in PARTS:
        v = scores.get(p, score)
        parts.append(PartScore(part=p, score=v, evidence=[evidence] if v is not None else [], reason="r"))
    return Evaluation(parts=parts, experience_state=state, strengths=["Teliti"], development_areas=["Presentasi"],
                      potential="normal", potential_reason="")


def _screen(email: str | None = "a@example.com") -> ScreenOutcome:
    return ScreenOutcome(
        CvScreen(
            contact=Contact(name="Ani", email=email, phone="0812"),
            results=[ItemResult(item_id="m1", status="met", evidence="Menguasai Excel")],
            evaluation=evaluation(),
            gaps=[],
            recommendation="shortlist",
            profile=Profile(skills=["Excel"], years_experience=5, roles=["Accountant"]),
        ),
        None,
        None,
    )


def fixed_brief() -> InterviewBrief:
    q = [
        BriefQuestion(
            question=f"Pertanyaan {n}?", checks="trait", about="Teliti", cv_quote=None,
            good_answer="Memberi contoh nyata", weak_answer="Jawaban umum",
        )
        for n in (1, 2, 3)
    ]
    return InterviewBrief(summary="Ringkasan", gaps=["Belum ada pengalaman audit"], questions=q)


@pytest.fixture
def sent_emails(monkeypatch):
    sent = []

    async def fake(to, job_title):
        sent.append((to, job_title))
    monkeypatch.setattr(email, "send_rejection_email", fake)
    return sent


@pytest.fixture
def sent_invites(monkeypatch):
    sent = []

    async def fake(to, name, job_title, slots, link=None):
        sent.append((to, link))
    monkeypatch.setattr(email, "send_interview_invite", fake)
    return sent


@pytest.fixture
def sent_reminders(monkeypatch):
    sent = []

    async def fake(to, name, job_title, slots, link=None):
        sent.append((to, name, job_title, link))
    monkeypatch.setattr(email, "send_interview_reminder", fake)
    return sent


@pytest.fixture
def sent_staff(monkeypatch):
    sent = []

    async def fake(subject, body):
        sent.append((subject, body))
    monkeypatch.setattr(email, "send_staff_email", fake)
    return sent


@pytest.fixture
def sent_confirmations(monkeypatch):
    """(to, link) of every confirmation request the pipeline sends."""
    sent = []

    async def fake(to, name, job_title, location, link, days):
        sent.append((to, link))
    monkeypatch.setattr(email, "send_confirmation_request", fake)
    return sent


@pytest_asyncio.fixture
async def pipeline(db_pool, sent_emails, sent_invites, sent_confirmations, monkeypatch):
    async def fake_download(path):
        return b"%PDF-1.4 test"

    async def fake_screen(data, mime, checklist):
        return _screen()
    monkeypatch.setattr(storage, "download_cv", fake_download)
    async def fake_brief(data, mime, checklist, screen):
        return brief.BriefOutcome(fixed_brief(), None, None)
    monkeypatch.setattr(screening, "screen_cv", fake_screen)
    monkeypatch.setattr(brief, "make_brief", fake_brief)
    runner.init(await checkpointer())  # the app's own saver, so these tests run on the strict serde
    yield
    await asyncio.gather(*runner._tasks)  # let fire-and-forget runs finish before the pool closes


@pytest.fixture
def email_fails_once(pipeline, sent_emails, monkeypatch):
    """The first send raises (as a Resend 429 would); later sends are recorded in sent_emails."""
    failures = [RuntimeError("Resend 429")]

    async def flaky(to, job_title):
        if failures:
            raise failures.pop()
        sent_emails.append((to, job_title))
    monkeypatch.setattr(email, "send_rejection_email", flaky)


UNREADABLE = ScreenOutcome(None, "unreadable", "not a PDF")


@pytest.fixture
def outcome_unreadable(pipeline, monkeypatch):
    async def fake_screen(data, mime, checklist):
        return UNREADABLE
    monkeypatch.setattr(screening, "screen_cv", fake_screen)


async def _open_job() -> str:
    checklist = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Menguasai Excel")], excluded=[])
    job = await db.create_job("Finance Manager", "Menguasai Excel", "Teliti", checklist, None)
    await db.lock_job(str(job["id"]))
    await db.set_interview_link(str(job["id"]), "https://cal.com/ceo+hr")
    # New jobs default to the automatic path (Longgar); most tests walk the manual flow, so start them without it
    await db.set_auto_advance(str(job["id"]), False, "ketat")
    # Invites list free interview slots (decision 5 Dec 2026): every test job gets three, a day apart
    from datetime import datetime, timedelta, timezone
    base = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(days=2)
    for d in range(3):
        await db.add_slot(str(job["id"]), base + timedelta(days=d), base + timedelta(days=d, minutes=30))
    return str(job["id"])


@pytest_asyncio.fixture
async def app_id(pipeline):
    job_id = await _open_job()
    return await db.create_application(job_id, f"{job_id}/cv.pdf", "cv.pdf", "application/pdf")


@pytest.fixture
def brief_sequence(pipeline, monkeypatch):
    """Make the stubbed make_brief return these, one per call."""
    def _set(*outcomes):
        it = iter(outcomes)

        async def fake_brief(data, mime, checklist, screen):
            return next(it)
        monkeypatch.setattr(brief, "make_brief", fake_brief)
    return _set


@pytest.fixture
def screen_sequence(pipeline, monkeypatch):
    """Make the stubbed screen_cv return (or raise) these, one per call."""
    def _set(*outcomes):
        it = iter(outcomes)

        async def fake_screen(data, mime, checklist):
            o = next(it)
            if isinstance(o, Exception):
                raise o
            return o
        monkeypatch.setattr(screening, "screen_cv", fake_screen)
    return _set


@pytest_asyncio.fixture
async def two_app_ids(screen_sequence):
    screen_sequence(_screen("A@example.com"), _screen("a@example.com"))
    job_id = await _open_job()
    return [await db.create_application(job_id, f"{job_id}/{n}.pdf", f"{n}.pdf", "application/pdf") for n in (1, 2)]


async def stage_path(application_id: str) -> list[str | None]:
    async with db.pool.connection() as conn:
        cur = await conn.execute(
            "select from_stage, to_stage from stage_events where application_id = %s order by id", (application_id,)
        )
        rows = await cur.fetchall()
    return [rows[0]["from_stage"]] + [r["to_stage"] for r in rows]


async def to_ready(application_id: str, by: str | None = None) -> None:
    """From hr_shortlist: HR asks the candidate to confirm, they answer, HR approves "Siap wawancara" (shortlisted)."""
    await runner.resume(application_id, "shortlist", by)
    await runner.resume(application_id, "answered", None)
    await runner.resume(application_id, "approve", by)


async def to_invited(application_id: str, by: str | None = None) -> None:
    await to_ready(application_id, by)
    await runner.resume(application_id, "invite", by)


async def legacy_shortlisted(application_id: str) -> None:
    """A shortlisted run paused at wait_next_stage by the current code, as after Reject then Undo. (A checkpoint
    paused there before Phase 2 keeps its stored ["reject"] instead.)"""
    await runner.run_screening(application_id)
    await db.set_stage(application_id, "shortlisted")
    # Start the thread afresh, as if unreject had just routed it back to wait_next_stage (the only edge left
    # into it), then run to its interrupt.
    cfg = runner._cfg(application_id)
    await runner._graph.checkpointer.adelete_thread(application_id)
    await runner._graph.aupdate_state(
        cfg, {"application_id": application_id, "rejected_from": "wait_next_stage"}, as_node="unreject"
    )
    await runner._graph.ainvoke(None, cfg)


async def wait_for_stage(application_id: str, stage: str, timeout: float) -> bool:
    for _ in range(int(timeout * 10)):
        if (await db.get_application(application_id))["stage"] == stage:
            return True
        await asyncio.sleep(0.1)
    return False


def _make_user(role: str):
    auth = supabase().auth.admin
    res = auth.create_user(
        {"email": f"{role}-{uuid.uuid4().hex[:8]}@test.local", "password": uuid.uuid4().hex, "email_confirm": True}
    )
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute("insert into profiles (id, role) values (%s, %s)", (res.user.id, role))
    return auth, User(id=res.user.id, role=role)


@pytest.fixture
def hr_user():
    auth, user = _make_user("hr")
    yield user
    _wipe()  # jobs.created_by blocks deleting the profile
    auth.delete_user(user.id)  # profile cascades


@pytest.fixture
def ceo_user():
    auth, user = _make_user("ceo")
    yield user
    _wipe()  # stage_events.by_user blocks deleting the profile
    auth.delete_user(user.id)


@pytest.fixture
def as_user():
    def _set(user: User):
        app.dependency_overrides[current_user] = lambda: user
    return _set


class ScriptedChatModel(GenericFakeChatModel):
    """Answers with the scripted AIMessages in order (an Exception in the script is raised) and records each call's
    input messages in `calls`. With `gate`, every call waits for that asyncio.Event first. Like the OpenAI API, it
    rejects a history where a tool call is not answered by a ToolMessage before the next message."""

    messages: Iterator[Any]
    calls: list = []
    gate: Any = None

    def bind_tools(self, tools, **kwargs):
        return self

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        # ainvoke (the morning run) takes the same scripted path as the chat's streaming
        return await agenerate_from_stream(self._astream(messages, stop, run_manager, **kwargs))

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        # GenericFakeChatModel's stream drops tool_calls, so the whole message goes out as one chunk.
        self.calls.append(messages)
        unanswered = set()
        for m in messages:
            if isinstance(m, ToolMessage):
                unanswered.discard(m.tool_call_id)
            elif unanswered:
                raise ValueError("An assistant message with tool_calls must be followed by tool messages")
            if isinstance(m, AIMessage):
                unanswered = {tc["id"] for tc in m.tool_calls}
        if self.gate:
            await self.gate.wait()
        message = next(self.messages)
        if isinstance(message, Exception):
            raise message
        yield ChatGenerationChunk(
            message=AIMessageChunk(
                content=message.content, tool_calls=message.tool_calls, id=message.id, usage_metadata=message.usage_metadata
            )
        )


@pytest_asyncio.fixture
async def scripted_chat(db_pool):
    saver = await checkpointer()
    original = dict(chat_agent._agents)  # put back after the test, so no later test runs on a scripted model

    def _set(*messages, gate=None) -> ScriptedChatModel:
        model = ScriptedChatModel(messages=iter(messages), gate=gate)
        chat_agent.init(saver, model=model)
        return model
    yield _set
    chat_agent._agents.clear()
    chat_agent._agents.update(original)
