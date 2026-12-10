import hashlib
import hmac
import json

import httpx
import pytest

from app import candidate_chat, db, main, notify, phone, whatsapp
from app.candidate_chat import Fields, Salary, Turn
from app.config import settings
from app.pipeline import runner
from tests.conftest import _screen

NUMBER = "+6281234567890"
SESSION = "0d333003-eb12-4f48-a194-c5268184e4ee"


@pytest.mark.parametrize("raw, e164", [
    ("0812-3456-7890", NUMBER), ("62812 3456 7890", NUMBER), ("+62 (812) 3456.7890", NUMBER),
    ("+62 (0)812 3456 7890", NUMBER), ("0062 812 3456 7890", NUMBER), ("6281234567890@c.us", NUMBER),
    ("0812", None), ("+1 415 555 0100", None), ("", None), (None, None), ("abc", None),
])
def test_normalize(raw, e164):
    assert phone.normalize(raw) == e164


@pytest.fixture
def wa(monkeypatch):
    """WhatsApp on, with a fake OpenWA that records every send."""
    sent = []

    async def fake(phone_e164, text):
        sent.append((phone_e164, text))
    monkeypatch.setattr(settings, "openwa_url", "https://openwa.test/api")
    monkeypatch.setattr(settings, "openwa_api_key", "k")
    monkeypatch.setattr(settings, "openwa_session", SESSION)
    monkeypatch.setattr(settings, "whatsapp_webhook_secret", "wa-secret")
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", True)  # the sender filter has its own tests below
    monkeypatch.setattr(whatsapp, "_transport", fake)
    return sent


def _with_phone(email="a@example.com", number="0812-3456-7890"):
    o = _screen(email)
    o.screen.contact.phone = number
    return o


async def test_same_phone_with_another_email_is_one_person(screen_sequence):
    from tests.conftest import _open_job
    screen_sequence(_with_phone("a@example.com"), _with_phone("other@example.com"))
    job = await _open_job()
    a = await db.create_application(job, f"{job}/1.pdf", "1.pdf", "application/pdf")
    b = await db.create_application(job, f"{job}/2.pdf", "2.pdf", "application/pdf")
    await runner.run_screening(a)
    await runner.run_screening(b)
    one, two = await db.get_application(a), await db.get_application(b)
    assert one["candidate_id"] == two["candidate_id"] and one["phone_e164"] == NUMBER


async def test_a_whatsapp_only_candidate_is_asked_on_whatsapp(app_id, hr_user, wa, screen_sequence, sent_confirmations):
    screen_sequence(_with_phone(email=None))
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    assert sent_confirmations == [] and len(wa) == 1 and wa[0][0] == NUMBER and "/konfirmasi/" in wa[0][1] and "STOP" in wa[0][1]
    assert (await db.get_application(app_id))["contact_state"] == "sent"


async def test_without_whatsapp_a_phone_only_candidate_cannot_be_asked(client, app_id, hr_user, as_user, screen_sequence):
    screen_sequence(_with_phone(email=None))
    await runner.run_screening(app_id)
    as_user(hr_user)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "shortlist"})
    assert r.status_code == 409 and r.json() == {"detail": "Tambahkan email dulu"}


async def _asked(app_id, hr_user, screen_sequence):
    screen_sequence(_with_phone())
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)


def _turn(**fields) -> Turn:
    reply = fields.pop("reply", "Terima kasih, Kak.")
    flags = {k: fields.pop(k) for k in ("escalate", "opt_out", "offer_hr", "escalate_reason") if k in fields}
    base = {"interest": None, "start_date_text": None, "expected_salary": None, "domicile": None, "interview_availability": None}
    return Turn(reply=reply, fields=Fields(**{**base, **fields}), corrections=[], escalate=flags.get("escalate", False),
                escalate_reason=flags.get("escalate_reason", "minta_hr" if flags.get("escalate") else None),
                opt_out=flags.get("opt_out", False), offer_hr=flags.get("offer_hr", False))


@pytest.fixture
def agent(monkeypatch):
    """Make the candidate agent's next AI turns these."""
    def _set(*turns):
        it = iter(turns)

        async def fake(c, name, history):
            return next(it, None), (100, 20)  # run out: as if the model failed (the HR-mode listener may ask too)
        monkeypatch.setattr(candidate_chat, "_turn", fake)
    return _set


def _event(text, msg_id="m1", sender="6281234567890@c.us", **data):
    """OpenWA's message.received delivery (docs.open-wa.org/guides/webhooks)."""
    return {"event": "message.received", "timestamp": "2026-12-04T10:00:00.000Z", "sessionId": SESSION,
            "idempotencyKey": f"k-{msg_id}", "deliveryId": f"dlv_{msg_id}",
            "data": {"id": msg_id, "from": sender, "to": "6280000000000@c.us", "chatId": sender, "body": text,
                     "type": "text", "timestamp": 1764842400, "fromMe": False, "isGroup": False, "kind": "individual",
                     "author": None, **data}}


async def _post(client, body, secret="wa-secret"):
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return await client.post("/webhooks/whatsapp", content=raw,
                             headers={"X-OpenWA-Signature": sig, "Content-Type": "application/json"})


async def _inbound(client, text, msg_id="m1", sender="6281234567890@c.us"):
    return await _post(client, _event(text, msg_id, sender))


async def test_one_free_reply_fills_the_answers_and_moves_on(client, app_id, hr_user, wa, screen_sequence, agent):
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(interest=True, domicile="Bekasi Timur", start_date_text="Senin",
                expected_salary=Salary(raw="5 jtan", min=5_000_000, max=None, kind="exact"), reply="Siap, Kak. Terima kasih!"))
    r = await _inbound(client, "minat kak, gaji 5 jtan, bisa mulai senin, saya di bekasi timur")
    assert r.json() == {"status": "ok"}
    assert await runner.paused_step(app_id) == "hr_approve"
    c = await db.confirmation_row(app_id)
    assert (c["salary_raw"], c["salary_min"], c["salary_kind"], c["domicile"]) == ("5 jtan", 5_000_000, "exact", "Bekasi Timur")
    assert wa[-1] == (NUMBER, "Siap, Kak. Terima kasih!")
    async with db.pool.connection() as conn:
        rows = await (await conn.execute("select direction from whatsapp_messages order by id")).fetchall()
        run = await (await conn.execute("select input_tokens from ai_runs where step = 'candidate_chat'")).fetchone()
    assert [r["direction"] for r in rows] == ["out", "in", "out"] and run["input_tokens"] == 100
    assert (await _inbound(client, "minat kak")).json() == {"status": "duplicate"}  # same message id again


async def test_a_partial_reply_is_kept_and_waits(client, app_id, hr_user, wa, screen_sequence, agent):
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(interest=True, reply="Boleh tahu kisaran gajinya, Kak?"),
          _turn(interest=True, domicile="Bekasi", start_date_text="Segera",
                expected_salary=Salary(raw="4-5 juta", min=4_000_000, max=5_000_000, kind="range")))
    await _inbound(client, "minat kak", "m1")
    assert await runner.paused_step(app_id) == "wait_confirmation"
    assert (await db.confirmation_row(app_id))["interest"] is True
    await _inbound(client, "4-5 juta, bekasi, segera", "m2")
    assert await runner.paused_step(app_id) == "hr_approve"


async def test_stop_withdraws_and_nobody_writes_again(client, app_id, hr_user, wa, screen_sequence):
    await _asked(app_id, hr_user, screen_sequence)
    await _inbound(client, "STOP")
    assert (await db.get_application(app_id))["stage"] == "withdrawn"
    assert wa[-1] == (NUMBER, candidate_chat.STOP_REPLY)
    with pytest.raises(whatsapp.WhatsAppError):
        await whatsapp.send_text(NUMBER, "halo")
    assert not notify.can_whatsapp(await db.get_application(app_id))


async def test_not_interested_withdraws_this_job(client, app_id, hr_user, wa, screen_sequence, agent):
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(interest=False, opt_out=True, reply="Terima kasih atas kabarnya, Kak."))
    await _inbound(client, "maaf kak sudah dapat kerja")
    assert (await db.get_application(app_id))["stage"] == "withdrawn"


async def _conversation(app_id: str) -> str:
    async with db.pool.connection() as conn:
        row = await (await conn.execute(
            "select c.conversation from candidates c join applications a on a.candidate_id = c.id where a.id = %s", (app_id,))).fetchone()
    return row["conversation"]


async def test_asking_for_hr_hands_the_conversation_over(client, app_id, hr_user, wa, screen_sequence, agent):
    await _asked(app_id, hr_user, screen_sequence)
    agent(_turn(escalate=True, reply="Pertanyaan Anda kami teruskan ke tim HR."))
    await _inbound(client, "boleh bicara dengan HR?", "m1")
    assert (await db.get_application(app_id))["contact_state"] == "wants_hr"
    assert await _conversation(app_id) == "waiting_hr"  # 20261209000029: HR holds it now
    sent = len(wa)
    await _inbound(client, "halo?", "m2")  # silent: HR answers (or the agent, once, after 12 hours)
    assert len(wa) == sent


async def test_a_failed_turn_gets_the_safe_reply_and_goes_to_hr(client, app_id, hr_user, wa, screen_sequence, agent):
    await _asked(app_id, hr_user, screen_sequence)
    agent(None)
    await _inbound(client, "???", "m1")  # the AI failed twice: a safe reply, and HR
    assert wa[-1] == (NUMBER, candidate_chat.SAFE_REPLY)
    assert await _conversation(app_id) == "waiting_hr"


async def test_the_webhook_needs_its_secret_before_anything_else(client, wa):
    assert (await _post(client, _event("halo"), secret="nope")).status_code == 401
    r = await client.post("/webhooks/whatsapp", json=_event("halo"))  # unsigned
    assert r.status_code == 401


@pytest.mark.parametrize("body", [
    _event("group", "g1", "120363@g.us", isGroup=True), _event("", "s1", type="sticker"), _event("hi", ""),  # an image is a CV now
    _event("sent by us", "o1", fromMe=True), {**_event("hi"), "event": "message.sent"},
    {**_event("hi"), "sessionId": "another-session"}, _event("hi", "u1", "+1 415 555 0100@c.us"), ["not", "an", "object"],
])
async def test_unusable_messages_are_ignored_not_refused(client, wa, body):
    r = await _post(client, body)
    assert r.status_code == 200 and r.json() == {"status": "ignored"}


@pytest.fixture
def handled(monkeypatch):
    """The messages the candidate agent was given, instead of answering them."""
    seen = []

    async def fake(phone_e164, text, message_id, problem=None):
        seen.append(phone_e164)
    monkeypatch.setattr(candidate_chat, "handle", fake)
    return seen


async def _logged_in() -> int:
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select count(*) as n from whatsapp_messages where direction = 'in'")).fetchone()
    return row["n"]


async def test_an_empty_allow_list_processes_no_message(client, wa, handled, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", False)
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", "")
    r = await _inbound(client, "halo kak")
    assert r.status_code == 200 and r.json() == {"status": "ignored"}
    assert handled == [] and await _logged_in() == 0 and wa == []


async def test_only_listed_numbers_are_processed(client, wa, handled, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", False)
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", "0812-3456-7890 ; +62 857 1111 2222")  # any written form
    assert (await _inbound(client, "halo", "m1")).json() == {"status": "ok"}
    assert (await _inbound(client, "halo", "m2", "6289900001111@c.us")).json() == {"status": "ignored"}
    assert handled == [NUMBER] and await _logged_in() == 1


async def test_allow_all_numbers_processes_every_number(client, wa, handled, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", True)
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", "0811-0000-0000")  # the flag wins over the list
    assert (await _inbound(client, "halo", "m1", "6289900001111@c.us")).json() == {"status": "ok"}
    assert handled == ["+6289900001111"]


async def test_a_privacy_id_sender_is_filtered_by_its_resolved_phone(client, wa, handled, openwa, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", False)
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", "0811-0000-0000")
    r = await _inbound(client, "halo", "m1", "123456789012345@lid")  # resolves to NUMBER, which is not listed
    assert r.json() == {"status": "ignored"} and handled == []
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", NUMBER)
    assert (await _inbound(client, "halo", "m2", "123456789012345@lid")).json() == {"status": "ok"}


@pytest.mark.parametrize("raw, numbers", [
    ("", set()), (" , ;\n", set()), ("0812-3456-7890", {NUMBER}),
    ("0812-3456-7890, +62 857 1111 2222\n0812 3456 7890", {NUMBER, "+6285711112222"}),
    ("not-a-number, +1 415 555 0100, 0812-3456-7890", {NUMBER}),  # unreadable entries are skipped, not fatal
])
def test_the_allow_list_reads_any_written_form(raw, numbers, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allowed_numbers", raw)
    assert whatsapp.allowed_numbers() == numbers


@pytest.mark.parametrize("raw, expected", [("", False), ("  ", False), ("false", False), ("true", True), ("1", True)])
def test_a_blank_allow_all_flag_is_off(raw, expected):
    from app.config import Settings
    s = Settings(database_url="x", supabase_url="x", supabase_service_key="x", whatsapp_allow_all_numbers=raw)
    assert s.whatsapp_allow_all_numbers is expected
    assert Settings(database_url="x", supabase_url="x", supabase_service_key="x").whatsapp_allow_all_numbers is False


@pytest.fixture
def openwa(monkeypatch):
    """A fake OpenWA REST API; returns the requests it got. Set .reply to change what it answers."""
    seen = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/phone"):
            return httpx.Response(200, json={"contactId": "123456789012345@lid", "phone": "6281234567890"})
        return httpx.Response(201, json={"messageId": "true_6281234567890@c.us_3EB0", "timestamp": 1764842400})
    monkeypatch.setattr(whatsapp, "_http", httpx.MockTransport(handle))
    monkeypatch.setattr(settings, "openwa_url", "https://openwa.test/api")
    monkeypatch.setattr(settings, "openwa_api_key", "k")
    monkeypatch.setattr(settings, "openwa_session", SESSION.upper())  # case doesn't matter
    return seen


async def test_a_send_goes_to_openwa_send_text_with_the_session_id(client, openwa):
    await whatsapp.send_text(NUMBER, "Halo Kak")
    send = openwa[-1]
    assert send.method == "POST" and send.url.path == f"/api/sessions/{SESSION}/messages/send-text"
    assert send.headers["X-API-Key"] == "k" and json.loads(send.content) == {"chatId": "6281234567890@c.us", "text": "Halo Kak"}


@pytest.mark.parametrize("reply", [httpx.Response(403, json={}), httpx.Response(201, text="<html>proxy</html>"),
                                   httpx.Response(201, json=["odd"])])
async def test_any_refused_or_odd_answer_is_a_whatsapp_error_or_ok(client, openwa, monkeypatch, reply):
    monkeypatch.setattr(whatsapp, "_http", httpx.MockTransport(lambda req: reply))
    if reply.status_code >= 400:
        with pytest.raises(whatsapp.WhatsAppError):
            await whatsapp.send_text(NUMBER, "Halo")
    else:
        await whatsapp.send_text(NUMBER, "Halo")  # accepted: an odd body never escapes as another error


async def test_a_session_name_is_refused_so_email_takes_over(client, openwa, monkeypatch):
    monkeypatch.setattr(settings, "openwa_session", "hr-agentic-demo")
    with pytest.raises(whatsapp.WhatsAppError):
        await whatsapp.send_text(NUMBER, "Halo")


async def test_a_privacy_id_sender_is_resolved_to_the_phone(openwa, monkeypatch):
    assert await whatsapp.phone_of("123456789012345@lid") == NUMBER
    assert openwa[-1].url.raw_path == f"/api/sessions/{SESSION}/contacts/123456789012345%40lid/phone".encode()
    monkeypatch.setattr(whatsapp, "_http", httpx.MockTransport(lambda req: httpx.Response(404, json={})))
    assert await whatsapp.phone_of("123456789012345@lid") is None  # unknown contact: ignored, not retried forever


def test_the_chat_agent_writes_start_dates_as_dates():
    from datetime import datetime, timezone
    assert candidate_chat._today(datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)) == "6 Desember 2026"  # WIB is +7
    assert "{today}" in candidate_chat.PROMPT and "bulan depan" in candidate_chat.PROMPT


async def test_send_text_paces_back_to_back_messages_with_delay_and_jitter(client, wa, monkeypatch):
    now = [100.0]
    slept = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(round(seconds, 3))
        now[0] += seconds

    monkeypatch.setattr(settings, "whatsapp_delay_between_messages_ms", 3000)
    monkeypatch.setattr(whatsapp, "_clock", lambda: now[0])
    monkeypatch.setattr(whatsapp, "_sleep", fake_sleep)
    monkeypatch.setattr(whatsapp, "_jitter_ms", lambda: 1200.0)

    await whatsapp.send_text(NUMBER, "Pesan 1")  # first message sends immediately
    assert slept == []

    now[0] += 0.5  # 0.5s elapsed; target is 3.0 + 1.2 = 4.2s -> sleeps 3.7s
    await whatsapp.send_text(NUMBER, "Pesan 2")
    assert slept == [3.7]

    now[0] += 10.0  # already waited longer than delay + jitter -> no extra sleep
    await whatsapp.send_text(NUMBER, "Pesan 3")
    assert slept == [3.7]
    assert [m[1] for m in wa] == ["Pesan 1", "Pesan 2", "Pesan 3"]


@pytest.mark.parametrize("raw, expected", [("", 3000), ("  ", 3000), ("0", 0), ("4500", 4500), ("-100", 0)])
def test_delay_between_messages_setting_defaults_and_clamps(raw, expected):
    from app.config import Settings
    s = Settings(database_url="x", supabase_url="x", supabase_service_key="x", whatsapp_delay_between_messages_ms=raw)
    assert s.whatsapp_delay_between_messages_ms == expected


async def test_openwa_gets_its_200_before_the_agent_answers(client, wa, monkeypatch):
    order = []

    async def handle(*_):
        order.append("answer")
    monkeypatch.setattr(candidate_chat, "handle", handle)
    raw = json.dumps(_event("halo", "early")).encode()
    sig = "sha256=" + hmac.new(b"wa-secret", raw, hashlib.sha256).hexdigest()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/webhooks/whatsapp", "raw_path": b"/webhooks/whatsapp", "root_path": "", "query_string": b"",
             "headers": [(b"host", b"test"), (b"content-type", b"application/json"),
                         (b"x-openwa-signature", sig.encode())], "client": ("1.2.3.4", 1), "server": ("test", 80)}

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            order.append(message["status"])
    await main.app(scope, receive, send)
    assert order == [200, "answer"]


async def test_a_failed_answer_is_retried_and_the_message_kept(client, wa, monkeypatch):
    calls = []

    async def handle(*_):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("model down")
    monkeypatch.setattr(candidate_chat, "handle", handle)
    r = await _inbound(client, "halo", "retry1")
    assert r.json()["status"] == "ok" and len(calls) == 2
    assert (await _inbound(client, "halo", "retry1")).json()["status"] == "duplicate"  # OpenWA's own retry


async def test_an_answer_that_keeps_failing_stops_after_three_tries(client, wa, monkeypatch):
    calls = []

    async def handle(*_):
        calls.append(1)
        raise RuntimeError("model down")
    monkeypatch.setattr(candidate_chat, "handle", handle)
    assert (await _inbound(client, "halo", "retry2")).status_code == 200
    assert len(calls) == 3
    async with db.pool.connection() as conn:  # kept, so HR sees the unanswered message
        row = await (await conn.execute("select count(*) as n from whatsapp_messages where external_id = 'retry2'")).fetchone()
    assert row["n"] == 1


async def test_the_send_gap_counts_from_the_start_of_the_previous_send(client, wa, monkeypatch):
    now, slept = [100.0], []

    async def fake_sleep(seconds):
        slept.append(round(seconds, 3))
        now[0] += seconds

    async def slow(phone_e164, text):  # OpenWA's typing pause: 5 s inside the send
        wa.append((phone_e164, text))
        now[0] += 5
    monkeypatch.setattr(settings, "whatsapp_delay_between_messages_ms", 3000)
    monkeypatch.setattr(whatsapp, "_clock", lambda: now[0])
    monkeypatch.setattr(whatsapp, "_sleep", fake_sleep)
    monkeypatch.setattr(whatsapp, "_jitter_ms", lambda: 1200.0)
    monkeypatch.setattr(whatsapp, "_transport", slow)
    await whatsapp.send_text(NUMBER, "Pesan 1")
    await whatsapp.send_text(NUMBER, "Pesan 2")  # 5 s since Pesan 1 started, more than 4.2 s: no wait
    assert slept == [] and [m[1] for m in wa] == ["Pesan 1", "Pesan 2"]
