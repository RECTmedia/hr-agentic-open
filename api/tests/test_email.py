import pytest
import resend

from app import email


def _capture(monkeypatch):
    sent = []

    async def fake(to, subject, body):
        sent.append((to, subject, body))
    monkeypatch.setattr(email, "send_email", fake)
    return sent


SLOTS = [{"start_at": __import__("datetime").datetime(2026, 12, 8, 3, tzinfo=__import__("datetime").timezone.utc)}]


async def test_invite_email_is_bahasa_with_slots_and_link(monkeypatch):
    sent = _capture(monkeypatch)
    await email.send_interview_invite("ani@example.com", "Ani", "Finance Manager", SLOTS, "https://cal.com/x")
    ((to, subject, body),) = sent
    assert to == ["ani@example.com"]
    assert subject == "Undangan wawancara: Finance Manager"
    assert body.startswith("Halo Ani,\n") and "1) Sel 8 Des, 10.00 WIB" in body and "https://cal.com/x" in body
    assert "bersama tim HR" in body and "CEO" not in body  # HR interviews alone


async def test_invite_without_name_greets_plainly(monkeypatch):
    sent = _capture(monkeypatch)
    for name in (None, " "):
        await email.send_interview_invite("ani@example.com", name, "Finance Manager", SLOTS)
    assert all(body.startswith("Halo,\n") for _, _, body in sent)


async def test_reminder_email_is_bahasa_with_link(monkeypatch):
    sent = _capture(monkeypatch)
    await email.send_interview_reminder("ani@example.com", "Ani", "Finance Manager", SLOTS, "https://cal.com/x")
    ((_, subject, body),) = sent
    assert subject == "Pengingat: jadwal wawancara Finance Manager"
    assert body.startswith("Halo Ani,\n") and "1) Sel 8 Des" in body and "https://cal.com/x" in body


_REAL_NO_SENDER = email._no_sender


async def test_no_sender_is_a_failure_and_logs_nothing_of_the_message(monkeypatch, caplog):
    monkeypatch.setattr(email, "_no_sender", _REAL_NO_SENDER)
    with pytest.raises(email.EmailError, match="Pengirim email belum diatur"):
        await email.send_email(["a@example.com"], "Subj", "Body https://x/confirm/tok", attachments=[{"filename": "r.pdf", "content": b"x"}])
    assert "not sent" in caplog.text
    assert not any(s in caplog.text for s in ("a@example.com", "Subj", "confirm/tok", "r.pdf"))


async def test_a_refused_smtp_login_is_logged_with_its_reason(monkeypatch, caplog):
    class Refusing:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, *a):
            raise email.smtplib.SMTPAuthenticationError(535, b"authentication failed")
    monkeypatch.setattr(email.settings, "smtp_host", "mail.example.com")
    monkeypatch.setattr(email.settings, "smtp_user", "hr@example.com")
    monkeypatch.setattr(email.smtplib, "SMTP", Refusing)
    with pytest.raises(email.EmailError):
        await email.send_email(["a@example.com"], "Subj", "Body")
    assert "SMTPAuthenticationError 535" in caplog.text and "a@example.com" not in caplog.text


async def test_smtp_sends_to_mailpit_with_reply_to_and_attachment(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def send_message(self, msg):
            sent.append(msg)
    monkeypatch.setattr(email.settings, "smtp_host", "localhost")
    monkeypatch.setattr(email.settings, "email_reply_to", "balas@example.com")
    monkeypatch.setattr(email.smtplib, "SMTP", FakeSMTP)
    await email.send_email(["a@example.com"], "Subj", "Body", attachments=[{"filename": "r.pdf", "content": b"%PDF"}])
    msg = sent[1]
    assert sent[0] == ("localhost", 1025) and msg["To"] == "a@example.com" and msg["Reply-To"] == "balas@example.com"
    assert [p.get_filename() for p in msg.iter_attachments()] == ["r.pdf"]

    def refuse(*a, **k):
        raise ConnectionRefusedError()
    monkeypatch.setattr(email.smtplib, "SMTP", refuse)
    with pytest.raises(email.EmailError, match="SMTP"):
        await email.send_email(["a@example.com"], "Subj", "Body")


async def test_send_email_calls_resend_with_all_recipients(monkeypatch):
    calls = []
    monkeypatch.setattr(email.settings, "resend_api_key", "key")
    monkeypatch.setattr(email.resend.Emails, "send", lambda params: calls.append(params))
    await email.send_email(["a@example.com", "b@example.com"], "Subj", "Body")
    assert calls[0]["to"] == ["a@example.com", "b@example.com"]
    assert calls[0]["subject"] == "Subj" and calls[0]["text"] == "Body"


async def test_send_failure_is_an_email_error_with_the_reason(monkeypatch):
    def refuse(params):
        raise resend.exceptions.ResendError(403, "validation_error", "The example.com domain is not allowed.", "")
    monkeypatch.setattr(email.settings, "resend_api_key", "key")
    monkeypatch.setattr(email.resend.Emails, "send", refuse)
    with pytest.raises(email.EmailError, match="example.com domain is not allowed"):
        await email.send_email(["a@example.com"], "Subj", "Body")


async def test_redirect_sends_everything_to_the_test_inbox(monkeypatch):
    calls = []
    monkeypatch.setattr(email.settings, "resend_api_key", "key")
    monkeypatch.setattr(email.settings, "email_redirect_to", "test@example.org")
    monkeypatch.setattr(email.resend.Emails, "send", lambda params: calls.append(params))
    await email.send_email(["a@example.com", "b@example.com"], "Subj", "Body")
    assert calls[0]["to"] == ["test@example.org"]
    assert calls[0]["subject"] == "[TEST to a@example.com, b@example.com] Subj" and calls[0]["text"] == "Body"


async def test_redirect_also_applies_to_smtp(monkeypatch):
    sent = []
    monkeypatch.setattr(email.settings, "email_redirect_to", "test@example.org")
    monkeypatch.setattr(email.settings, "smtp_host", "localhost")
    monkeypatch.setattr(email, "_smtp", lambda to, subject, *a: sent.append((to, subject)))
    await email.send_email(["a@example.com"], "Subj", "Body")
    assert sent == [(["test@example.org"], "[TEST to a@example.com] Subj")]
