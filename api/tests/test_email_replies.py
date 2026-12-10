"""Candidates answering by email (Cloudflare Email Routing → /webhooks/email, or Resend Inbound → /webhooks/resend), handled by the same agent as WhatsApp."""
import base64
import hashlib
import hmac
import json
import time

import pytest

from app import candidate_chat, db, email, inbound_email
from app.candidate_chat import Fields, Salary, Turn
from app.config import settings
from app.pipeline import runner

SECRET = "e" * 40


PASS = "ARC-Authentication-Results: i=1; mx.cloudflare.net; dkim=pass header.d=example.com; dmarc=pass\r\n"


def _mime(text, sender="a@example.com", msg_id="<m1@mail.example>", subject="Konfirmasi lamaran Finance Manager",
          extra="", verdict=PASS):
    return (f"{verdict}From: Ani <{sender}>\r\nTo: balasan@rectmedia.my.id\r\nSubject: {subject}\r\nMessage-ID: {msg_id}\r\n{extra}"
            f"Content-Type: text/plain; charset=utf-8\r\n\r\n{text}").encode()


async def _post(client, mime: bytes, secret=SECRET):
    body = json.dumps({"from": "a@example.com", "to": "balasan@rectmedia.my.id", "raw": base64.b64encode(mime).decode()}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return await client.post("/webhooks/email", content=body, headers={"X-Email-Signature": sig, "Content-Type": "application/json"})


@pytest.fixture
def mail(monkeypatch):
    """Email on, with the agent's replies recorded instead of sent."""
    sent = []

    async def fake_reply(to, subject, body, in_reply_to):
        sent.append((to, subject, body, in_reply_to))
    monkeypatch.setattr(settings, "email_webhook_secret", SECRET)
    monkeypatch.setattr(settings, "email_reply_to", "balasan@rectmedia.my.id")
    monkeypatch.setattr(email, "send_reply", fake_reply)
    return sent


def _turn(**fields) -> Turn:
    base = {"interest": None, "start_date_text": None, "expected_salary": None, "domicile": None, "interview_availability": None}
    reply = fields.pop("reply", "Terima kasih, Kak.")
    return Turn(reply=reply, fields=Fields(**{**base, **fields}), corrections=[], escalate=False, escalate_reason=None, opt_out=False)


def test_only_the_new_text_above_the_quote_is_kept():
    body = "Minat kak, gaji 5 juta\nsaya di Bekasi\n\nPada Jum, 4 Des 2026 pukul 10.00 Tim HR <hr@x.id> menulis:\n> Halo Ani\n> Mohon konfirmasi"
    assert inbound_email.new_text(body) == "Minat kak, gaji 5 juta\nsaya di Bekasi"
    assert inbound_email.new_text("ok\nOn Fri, Dec 4, 2026 at 10:00 HR wrote:\n> hi") == "ok"


async def test_the_webhook_needs_its_signature(client, mail):
    assert (await _post(client, _mime("halo"), secret="wrong")).status_code == 401


async def test_auto_replies_and_our_own_mail_are_ignored(client, mail):
    r = await _post(client, _mime("Saya sedang cuti", extra="Auto-Submitted: auto-replied\r\n"))
    assert r.json() == {"status": "ignored"}
    r = await _post(client, _mime("loop", sender="balasan@rectmedia.my.id", msg_id="<m2@x>"))
    assert r.json() == {"status": "ignored"} and mail == []


async def test_a_reply_by_email_fills_the_answers_and_the_agent_answers_by_email(client, app_id, hr_user, mail, sent_confirmations, monkeypatch):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    turns = iter([_turn(interest=True, domicile="Bekasi", start_date_text="Senin",
                        expected_salary=Salary(raw="5 juta", min=5_000_000, max=None, kind="exact"), reply="Siap, Kak. Terima kasih!")])

    async def fake(c, name, history):
        assert history[-1]["body"] == "Minat kak, gaji 5 juta, di Bekasi, bisa mulai Senin"  # quote stripped
        return next(turns), (100, 20)
    monkeypatch.setattr(candidate_chat, "_turn", fake)
    mime = _mime("Minat kak, gaji 5 juta, di Bekasi, bisa mulai Senin\r\n\r\nPada Jum, 4 Des 2026 Tim HR menulis:\r\n> Halo")
    assert (await _post(client, mime)).json() == {"status": "ok"}
    assert await runner.paused_step(app_id) == "hr_approve"
    [(to, subject, body, in_reply_to)] = mail
    assert to == "a@example.com" and subject.startswith("Konfirmasi") and in_reply_to == "<m1@mail.example>"
    assert body.startswith("Siap, Kak. Terima kasih!")
    assert (await _post(client, mime)).json() == {"status": "duplicate"}
    rows = await db.recent_email("a@example.com")
    assert [r["direction"] for r in rows] == ["in", "out"]


async def test_stop_by_email_stops_every_channel(client, app_id, hr_user, mail, sent_confirmations):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    assert (await _post(client, _mime("STOP"))).json() == {"status": "ok"}
    a = await db.get_application(app_id)
    assert a["stage"] == "withdrawn" and a["opted_out_at"] is not None
    assert mail[0][2].startswith(candidate_chat.STOP_REPLY)


@pytest.mark.parametrize("verdict", [
    "",  # no verdict at all
    "ARC-Authentication-Results: i=1; mx.cloudflare.net; dmarc=fail\r\n",
    # Cloudflare's verdict is the topmost; a "pass" the sender wrote further down counts for nothing
    "ARC-Authentication-Results: i=1; mx.cloudflare.net; dmarc=none\r\nARC-Authentication-Results: i=1; fake; dmarc=pass\r\n",
])
async def test_an_unverified_sender_is_kept_for_hr_but_never_acted_on(client, app_id, hr_user, as_user, mail, sent_confirmations, verdict):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    r = await _post(client, _mime("STOP", verdict=verdict))
    assert r.json() == {"status": "unverified"} and mail == []
    a = await db.get_application(app_id)
    assert a["stage"] == "confirming" and a["opted_out_at"] is None
    assert await db.recent_email("a@example.com") == []  # never in the agent's history
    as_user(hr_user)
    [sender] = (await client.get("/inbox/unmatched")).json()["senders"]
    [msg] = sender["messages"]
    assert sender["verified"] is False and msg["verified"] is False and msg["body"] == "STOP"


async def test_after_stop_no_email_goes_out_and_replies_are_capped(client, app_id, hr_user, mail, sent_confirmations):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    await _post(client, _mime("STOP"))
    assert len(mail) == 1  # the one confirmation of the STOP
    await _post(client, _mime("terima kasih", msg_id="<m9@x>"))
    assert len(mail) == 1  # nothing more after STOP, on email either


async def test_stop_from_an_address_with_no_candidate_is_remembered(client, mail):
    await _post(client, _mime("STOP", sender="baru@example.org"))
    assert await db.email_opted_out("baru@example.org")


def test_the_parser_keeps_a_city_line_and_drops_a_signature():
    assert inbound_email.new_text("Dari: Bekasi, bisa mulai Senin") == "Dari: Bekasi, bisa mulai Senin"
    assert inbound_email.new_text("STOP\n-- \nAni") == "STOP"
    assert inbound_email.parse("not base64!") is None


RESEND_SECRET = "whsec_" + base64.b64encode(b"r" * 24).decode()


async def _post_resend(client, email_id="em_1", secret=RESEND_SECRET, event="email.received"):
    body = json.dumps({"type": event, "data": {"email_id": email_id}})
    svix_id, ts = "msg_1", str(int(time.time()))
    key = base64.b64decode(secret.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{svix_id}.{ts}.{body}".encode(), hashlib.sha256).digest()).decode()
    headers = {"svix-id": svix_id, "svix-timestamp": ts, "svix-signature": f"v1,{sig}", "Content-Type": "application/json"}
    return await client.post("/webhooks/resend", content=body, headers=headers)


@pytest.fixture
def resend_inbox(monkeypatch, mail):
    """Resend Inbound on: inbox[email_id] = (mime, authentication) stands in for Resend's API; HR's copies recorded."""
    import resend
    inbox, forwarded = {}, []
    monkeypatch.setattr(settings, "resend_webhook_secret", RESEND_SECRET)
    monkeypatch.setattr(settings, "resend_api_key", "re_test")
    monkeypatch.setattr(settings, "email_forward_to", "hr@example.com")
    monkeypatch.setattr(resend.Emails.Receiving, "get", lambda email_id: {
        "from": "a@example.com", "subject": "Re: Konfirmasi", "text": "isi", "authentication": inbox[email_id][1],
        "raw": {"download_url": f"https://raw.example/{email_id}"}})

    async def download(url):
        return inbox[url.rsplit("/", 1)[1]][0]
    monkeypatch.setattr(inbound_email, "_download", download)
    monkeypatch.setattr(resend.Emails, "send", lambda params, options: forwarded.append((params, options)))
    return inbox, forwarded


async def test_the_resend_webhook_needs_its_signature(client, resend_inbox):
    assert (await _post_resend(client, secret="whsec_" + base64.b64encode(b"x" * 24).decode())).status_code == 401
    assert (await client.post("/webhooks/resend", content=b"{}")).status_code == 401
    assert (await _post_resend(client, event="email.sent")).json() == {"status": "ignored"}


async def test_a_reply_through_resend_is_answered_and_hr_gets_the_original(client, app_id, hr_user, mail, resend_inbox, sent_confirmations):
    inbox, forwarded = resend_inbox
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    inbox["em_1"] = (_mime("STOP"), {"spf": "pass", "dkim": "pass", "dmarc": "pass"})
    assert (await _post_resend(client)).json() == {"status": "ok"}
    assert (await db.get_application(app_id))["stage"] == "withdrawn"
    assert mail[0][2].startswith(candidate_chat.STOP_REPLY)
    [(params, options)] = forwarded
    assert params["to"] == ["hr@example.com"] and params["attachments"][0]["path"] == "https://raw.example/em_1"
    assert options == {"idempotency_key": "forward/em_1"}  # Resend's retry can't send HR a second copy
    assert (await _post_resend(client)).json() == {"status": "duplicate"}


@pytest.mark.parametrize("authentication", [None, {"spf": "pass", "dkim": "gray", "dmarc": "fail"}])
async def test_resends_verdict_not_a_header_decides_who_is_verified(client, app_id, hr_user, mail, resend_inbox, sent_confirmations, authentication):
    inbox, _ = resend_inbox
    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    inbox["em_1"] = (_mime("STOP"), authentication)  # the MIME carries a "dmarc=pass" header the sender could write
    assert (await _post_resend(client)).json() == {"status": "unverified"} and mail == []
    assert (await db.get_application(app_id))["opted_out_at"] is None


async def test_candidate_mail_carries_reply_to_and_staff_mail_does_not(monkeypatch):
    seen = []
    import resend
    monkeypatch.setattr(settings, "resend_api_key", "re_test")
    monkeypatch.setattr(settings, "email_reply_to", "balasan@rectmedia.my.id")
    monkeypatch.setattr(resend.Emails, "send", lambda params: seen.append(params))
    await email.send_email(["a@example.com"], "s", "b")
    await email.send_email(["hr@example.com"], "s", "b", reply_to=False)
    assert seen[0]["reply_to"] == "balasan@rectmedia.my.id" and "reply_to" not in seen[1]


async def test_the_raw_download_stops_past_the_size_cap(monkeypatch):
    import functools
    import httpx
    big = b"x" * (inbound_email.MAX_RAW + 1)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=big if req.url.path == "/big" else b"ok"))
    monkeypatch.setattr(httpx, "AsyncClient", functools.partial(httpx.AsyncClient, transport=transport))
    assert await inbound_email._download("https://raw.example/small") == b"ok"
    cut = await inbound_email._download("https://raw.example/big")  # just its start: enough headers for the "too big" reply
    assert inbound_email.MAX_RAW < len(cut) <= len(big)


async def test_a_refused_repeat_copy_is_quiet_and_a_real_failure_says_why(monkeypatch, caplog):
    import resend
    from resend.exceptions import ResendError
    monkeypatch.setattr(settings, "email_forward_to", "hr@example.com")
    errors = iter([ResendError(409, "invalid_idempotent_request", "Same idempotency key, different payload", ""),
                   ResendError(403, "validation_error", "The from domain is not verified", "")])

    def send(params, options):
        raise next(errors)
    monkeypatch.setattr(resend.Emails, "send", send)
    await inbound_email._forward("em_1", {"from": "a@example.com"}, "https://raw.example/em_1")
    assert "forwarding" not in caplog.text  # HR got this copy on the earlier delivery
    await inbound_email._forward("em_1", {"from": "a@example.com"}, "https://raw.example/em_1")
    assert "The from domain is not verified" in caplog.text


async def test_a_failed_email_answer_is_retried_after_the_200_and_the_email_kept(client, mail, monkeypatch):
    calls = []

    async def handle_email(*_):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("model down")
    monkeypatch.setattr(candidate_chat, "handle_email", handle_email)
    r = await _post(client, _mime("Halo", msg_id="<retry@mail.example>"))
    assert r.json()["status"] == "ok" and len(calls) == 2
    assert (await _post(client, _mime("Halo", msg_id="<retry@mail.example>"))).json()["status"] == "duplicate"


async def test_an_email_answer_that_keeps_failing_stops_after_three_tries(client, mail, monkeypatch):
    calls = []

    async def handle_email(*_):
        calls.append(1)
        raise RuntimeError("model down")
    monkeypatch.setattr(candidate_chat, "handle_email", handle_email)
    assert (await _post(client, _mime("Halo", msg_id="<fail@mail.example>"))).status_code == 200
    assert len(calls) == 3
    async with db.pool.connection() as conn:  # kept, so HR sees the unanswered email
        row = await (await conn.execute("select count(*) as n from email_messages where external_id = '<fail@mail.example>'")).fetchone()
    assert row["n"] == 1
