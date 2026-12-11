"""The chat on /karir: candidates log in with an emailed code or a password, then talk to the candidate agent."""
import re

import pytest

from app import email, karir_chat
from app.config import settings
from tests.test_cv_by_chat import stored, turns  # noqa: F401 (fixtures)


@pytest.fixture
def codes(monkeypatch):
    """Email on, with sent codes recorded instead of mailed."""
    sent = []

    async def fake(to, subject, body, attachments=None, reply_to=True, headers=None):
        sent.append((to[0], body))
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(email, "send_email", fake)
    monkeypatch.setattr(karir_chat, "_recent_codes", [])
    monkeypatch.setattr(karir_chat, "_recent_messages", {})
    return sent


async def _code(client, codes, address="sari@example.org"):
    assert (await client.post("/karir/auth/code", json={"email": address})).status_code == 200
    return re.search(r"\b(\d{6})\b", codes[-1][1]).group(1)


async def _login(client, codes, address="sari@example.org") -> dict:
    code = await _code(client, codes, address)
    res = await client.post("/karir/auth/login", json={"email": address, "code": code})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


async def test_code_login_creates_a_session(client, codes):
    code = await _code(client, codes, " Sari@Example.org ")
    assert codes[-1][0] == "sari@example.org"
    res = await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": code})
    assert res.status_code == 200
    me = await client.get("/karir/chat", headers={"Authorization": f"Bearer {res.json()['token']}"})
    assert me.status_code == 200 and me.json()["email"] == "sari@example.org"


async def test_wrong_code_five_times_kills_it(client, codes):
    code = await _code(client, codes)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": wrong})).status_code == 401
    assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": code})).status_code == 401


async def test_a_code_works_once(client, codes):
    code = await _code(client, codes)
    assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": code})).status_code == 200
    assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": code})).status_code == 401


async def test_second_code_within_a_minute_is_refused(client, codes):
    await _code(client, codes)
    assert (await client.post("/karir/auth/code", json={"email": "sari@example.org"})).status_code == 429
    assert len(codes) == 1


async def test_codes_are_capped_across_addresses(client, codes, monkeypatch):
    monkeypatch.setattr(karir_chat, "CODES_PER_MINUTE", 1)
    await _code(client, codes)
    assert (await client.post("/karir/auth/code", json={"email": "budi@example.org"})).status_code == 429


async def test_no_email_sender_is_503(client, codes, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "resend_api_key", "")
    res = await client.post("/karir/auth/code", json={"email": "sari@example.org"})
    assert res.status_code == 503 and codes == []


async def test_a_bad_address_is_422(client, codes):
    assert (await client.post("/karir/auth/code", json={"email": "bukan-email"})).status_code == 422


async def test_password_login_after_setting_it(client, codes):
    auth = await _login(client, codes)
    assert (await client.post("/karir/auth/password", json={"password": "pendek"}, headers=auth)).status_code == 422
    assert (await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=auth)).status_code == 200
    res = await client.post("/karir/auth/login", json={"email": "SARI@example.org", "password": "rahasia123"})
    assert res.status_code == 200 and res.json()["token"]


async def test_unknown_email_and_wrong_password_answer_the_same(client, codes):
    auth = await _login(client, codes)
    await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=auth)
    wrong = await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "salah12345"})
    unknown = await client.post("/karir/auth/login", json={"email": "orang@example.org", "password": "salah12345"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


async def test_password_locks_after_five_failures(client, codes):
    auth = await _login(client, codes)
    await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=auth)
    for _ in range(5):
        assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "salah12345"})).status_code == 401
    locked = await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "rahasia123"})
    unknown = await client.post("/karir/auth/login", json={"email": "orang@example.org", "password": "rahasia123"})
    # locked looks exactly like a wrong password: a stranger can't learn that this email has an account
    assert locked.status_code == unknown.status_code == 401 and locked.json() == unknown.json()
    assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "code": await _code(client, codes)})).status_code == 200


async def test_parallel_guesses_are_capped(client, codes, monkeypatch):
    import asyncio
    auth = await _login(client, codes)
    await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=auth)
    checked = []
    real = karir_chat.check_password

    def counting(password, stored):
        if stored != karir_chat._DUMMY:
            checked.append(password)
        return real(password, stored)
    monkeypatch.setattr(karir_chat, "check_password", counting)
    await asyncio.gather(*[client.post("/karir/auth/login", json={"email": "sari@example.org", "password": f"salah{i:05d}"})
                           for i in range(12)])
    assert len(checked) <= 5


async def test_logout_ends_the_session(client, codes):
    auth = await _login(client, codes)
    assert (await client.post("/karir/auth/logout", headers=auth)).status_code == 200
    assert (await client.get("/karir/chat", headers=auth)).status_code == 401


async def test_no_token_is_401(client):
    assert (await client.get("/karir/chat")).status_code == 401
    assert (await client.get("/karir/chat", headers={"Authorization": "Bearer nope"})).status_code == 401


async def _rows(address="sari@example.org"):
    from app import db
    async with db.pool.connection() as conn:
        return await (await conn.execute(
            "select direction, body, via from email_messages where address = %s order by id", (address,))).fetchall()


async def test_a_message_gets_the_agent_reply(client, codes, monkeypatch):
    from app import candidate_chat

    async def agent(ch, text, *a, **k):
        await ch.say(f"Halo Kak, soal: {text}", None)
    monkeypatch.setattr(candidate_chat, "converse", agent)
    auth = await _login(client, codes)
    assert (await client.post("/karir/chat", json={"text": "lowongan apa saja?"}, headers=auth)).status_code == 202
    got = (await client.get("/karir/chat", headers=auth)).json()["messages"]
    assert [(m["direction"], m["body"]) for m in got] == [("in", "lowongan apa saja?"), ("out", "Halo Kak, soal: lowongan apa saja?")]
    assert [r["via"] for r in await _rows()] == ["web", "web"]
    assert len(codes) == 1  # only the login code: the reply was never mailed


async def test_one_candidate_never_sees_another(client, codes):
    sari = await _login(client, codes)
    await client.post("/karir/chat", json={"text": "rahasia Sari"}, headers=sari)
    budi = await _login(client, codes, "budi@example.org")
    assert (await client.get("/karir/chat", headers=budi)).json()["messages"] == []


async def test_after_returns_only_newer(client, codes, monkeypatch):
    from app import candidate_chat

    async def silent(*a, **k):
        return None
    monkeypatch.setattr(candidate_chat, "converse", silent)
    auth = await _login(client, codes)
    await client.post("/karir/chat", json={"text": "satu"}, headers=auth)
    await client.post("/karir/chat", json={"text": "dua"}, headers=auth)
    first = (await client.get("/karir/chat", headers=auth)).json()["messages"][0]["id"]
    assert [m["body"] for m in (await client.get(f"/karir/chat?after={first}", headers=auth)).json()["messages"]] == ["dua"]


async def test_stop_keeps_the_message_but_no_reply(client, codes):
    auth = await _login(client, codes)
    await client.post("/karir/chat", json={"text": "STOP"}, headers=auth)
    await client.post("/karir/chat", json={"text": "halo"}, headers=auth)
    rows = await _rows()
    assert [(r["direction"], r["body"]) for r in rows][0] == ("in", "STOP")
    assert [r["direction"] for r in rows] == ["in", "out", "in"]  # the one STOP confirmation, then silence


async def test_empty_message_is_422(client, codes):
    auth = await _login(client, codes)
    assert (await client.post("/karir/chat", json={"text": "   "}, headers=auth)).status_code == 422


async def test_cv_upload_too_big_is_413(client, codes):
    auth = await _login(client, codes)
    big = b"%PDF-1.4 " + b"x" * (11 * 1024 * 1024)
    res = await client.post("/karir/chat/cv", files={"file": ("cv.pdf", big, "application/pdf")}, headers=auth)
    assert res.status_code == 413


async def _last_out(address="sari@example.org"):
    return [r["body"] for r in await _rows(address) if r["direction"] == "out"][-1]


async def _send_cv(client, auth):
    res = await client.post("/karir/chat/cv", files={"file": ("cv-sari.pdf", b"%PDF-1.4 cv sari", "application/pdf")}, headers=auth)
    assert res.status_code == 202


async def test_applying_by_web_chat_uses_the_login_email(client, codes, stored, turns, pipeline):
    from app import db
    from tests.conftest import _open_job
    from tests.test_cv_by_chat import _t

    job = await _open_job()
    auth = await _login(client, codes)
    turns(_t())
    await _send_cv(client, auth)
    turns(_t("choose_job", 1))
    await client.post("/karir/chat", json={"text": "saya mau lamar finance manager"}, headers=auth)
    assert "Balas YA" in await _last_out()
    turns()  # "ya" is decided by code
    await client.post("/karir/chat", json={"text": "Ya"}, headers=auth)
    async with db.pool.connection() as conn:
        app = await (await conn.execute("select contact_override from applications where job_id = %s", (job,))).fetchone()
    # whatever email the CV holds, the application is tied to the address that logged in
    assert app["contact_override"] == {"email": "sari@example.org"}


async def test_web_chat_refuses_a_second_application_for_the_same_email(client, codes, stored, turns):
    from app import db
    from tests.conftest import _open_job
    from tests.test_cv_by_chat import _t

    job = await _open_job()
    await db.create_application(job, f"{job}/x.pdf", "x.pdf", "application/pdf", "karir", f"{job}:x",
                                {"email": "SARI@example.org"}, consent=True)
    auth = await _login(client, codes)
    turns(_t())
    await _send_cv(client, auth)
    turns(_t("choose_job", 1))
    await client.post("/karir/chat", json={"text": "lamar finance"}, headers=auth)
    reply = await _last_out()
    assert "alamat email ini" in reply and "sudah melamar" in reply


async def test_refused_code_requests_do_not_use_the_cap(client, codes, monkeypatch):
    monkeypatch.setattr(karir_chat, "CODES_PER_MINUTE", 2)
    await _code(client, codes)
    for _ in range(3):  # "wait a minute" answers: no mail went out
        assert (await client.post("/karir/auth/code", json={"email": "sari@example.org"})).status_code == 429
    assert (await client.post("/karir/auth/code", json={"email": "budi@example.org"})).status_code == 200


async def test_messages_are_capped_per_candidate(client, codes, monkeypatch):
    from app import candidate_chat

    async def silent(*a, **k):
        return None
    monkeypatch.setattr(candidate_chat, "converse", silent)
    monkeypatch.setattr(karir_chat, "MESSAGES_PER_MINUTE", 2)
    auth = await _login(client, codes)
    assert (await client.post("/karir/chat", json={"text": "satu"}, headers=auth)).status_code == 202
    assert (await client.post("/karir/chat", json={"text": "dua"}, headers=auth)).status_code == 202
    assert (await client.post("/karir/chat", json={"text": "tiga"}, headers=auth)).status_code == 429
    budi = await _login(client, codes, "budi@example.org")
    assert (await client.post("/karir/chat", json={"text": "halo"}, headers=budi)).status_code == 202


async def test_a_waiting_candidate_message_is_filed_under_the_application(client, codes, app_id, hr_user, sent_confirmations):
    from app import db
    from app.pipeline import runner

    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)
    assert (await db.get_application(app_id))["stage"] == "confirming"
    auth = await _login(client, codes, "a@example.com")  # the screened CV's address
    await client.post("/karir/chat", json={"text": "Minat kak"}, headers=auth)
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select application_id::text from email_messages where direction = 'in' "
                                        "and body = 'Minat kak'")).fetchone()
    assert row["application_id"] == app_id  # not in "Pesan belum dikenali"


async def test_a_web_only_conversation_is_answered_on_the_web(client, codes):
    """Hand-back and the hourly HR fallback rebuild the channel from the last message: a web message stays on the web."""
    from app import candidate_chat, db

    async with db.pool.connection() as conn:
        cid = (await (await conn.execute("insert into candidates (email) values ('sari@example.org') returning id::text")).fetchone())["id"]
    await db.log_email("in", "sari@example.org", "halo", external_id="web:1", via="web")
    last = await db.last_message_of(cid)
    assert last["channel"] == "web"
    ch = candidate_chat.channel_for(last)
    await ch.say("Balasan", None)
    assert len(codes) == 0  # stored for the chat, never mailed
    assert (await _rows())[-1]["via"] == "web"


async def test_old_password_failures_expire(client, codes):
    from app import db

    auth = await _login(client, codes)
    await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=auth)
    for _ in range(4):
        await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "salah12345"})
    async with db.pool.connection() as conn:  # those four typos were 20 minutes ago
        await conn.execute("update candidate_passwords set failed_at = now() - interval '20 minutes'")
    await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "salah12345"})
    assert (await client.post("/karir/auth/login", json={"email": "sari@example.org", "password": "rahasia123"})).status_code == 200


async def test_a_huge_after_is_422_not_500(client, codes):
    auth = await _login(client, codes)
    assert (await client.get("/karir/chat?after=99999999999999999999", headers=auth)).status_code == 422


async def test_setting_a_password_ends_other_sessions(client, codes):
    here = await _login(client, codes)
    other = {"Authorization": f"Bearer {(await karir_chat._new_session('sari@example.org'))['token']}"}
    await client.post("/karir/auth/password", json={"password": "rahasia123"}, headers=here)
    assert (await client.get("/karir/chat", headers=other)).status_code == 401
    assert (await client.get("/karir/chat", headers=here)).status_code == 200


async def test_expired_sessions_and_codes_are_purged(client, codes):
    from app import db

    live = await _login(client, codes)
    async with db.pool.connection() as conn:
        await conn.execute("insert into candidate_sessions (token_hash, email, expires_at) values ('old', 'x@example.org', now() - interval '1 day')")
        await conn.execute("insert into candidate_login_codes (email, code_hash, expires_at) values ('x@example.org', 'h', now() - interval '1 hour')")
    await karir_chat.purge_expired()
    async with db.pool.connection() as conn:
        left = await (await conn.execute("select (select count(*) from candidate_sessions) s, (select count(*) from candidate_login_codes) c")).fetchone()
    assert (left["s"], left["c"]) == (1, 0)
    assert (await client.get("/karir/chat", headers=live)).status_code == 200


def test_the_web_chat_promises_updates_by_email_and_chat():
    from app import candidate_chat, chat_apply

    name = candidate_chat.web_channel("sari@example.org").name
    assert chat_apply.CV_REPLACED.format(channel=name).endswith("lewat email dan chat ini.")
    assert chat_apply.channel_code(candidate_chat.web_channel("sari@example.org")) == "email"


async def _shortlist(app_id, hr_user):
    from app.pipeline import runner

    await runner.run_screening(app_id)
    await runner.resume(app_id, "shortlist", hr_user.id)


async def _web_out(address="a@example.com"):
    return [r["body"] for r in await _rows(address) if r["direction"] == "out" and r["via"] == "web"]


async def test_a_logged_in_candidate_gets_follow_ups_in_the_chat(client, codes, app_id, hr_user, sent_confirmations):
    await _login(client, codes, "a@example.com")  # the screened CV's address
    await _shortlist(app_id, hr_user)
    assert sent_confirmations  # the email still goes out
    (follow_up,) = await _web_out()
    assert "konfirmasi" in follow_up.lower() and "/konfirmasi/" in follow_up  # the chat text, with the form link


async def test_no_login_no_chat_message(client, codes, app_id, hr_user, sent_confirmations):
    await _shortlist(app_id, hr_user)
    assert sent_confirmations and await _web_out() == []


async def test_a_message_already_in_the_conversation_is_not_posted_twice(client, codes, app_id):
    from app import db, notify

    await _login(client, codes, "a@example.com")
    app = {"id": app_id, "email": "a@example.com"}

    async def mail():  # HR's message by email is logged to the conversation, which the chat shows
        await db.log_email("out", "a@example.com", "Halo dari HR", app_id, subject="s", sent_by="hr")
    assert await notify.reach(app, mail, "Halo dari HR", sent_by="hr") is None
    assert [r["body"] for r in await _rows("a@example.com") if r["direction"] == "out"] == ["Halo dari HR"]


async def test_the_chat_alone_counts_as_reaching_them(client, codes, app_id):
    from app import email, notify

    await _login(client, codes, "a@example.com")

    async def failing():
        raise email.EmailError("SMTP down")
    assert await notify.reach({"id": app_id, "email": "a@example.com"}, failing, "Undangan wawancara") is None
    assert await _web_out() == ["Undangan wawancara"]


async def test_the_agents_reply_comes_before_the_follow_up_it_triggers(client, codes, app_id, hr_user, sent_confirmations, monkeypatch):
    """Complete answers move the run, which can send the next follow-up at once (the invite): the agent's own reply
    to the message must come first in the chat."""
    from app import candidate_chat, db
    from app.candidate_chat import Fields, Salary, Turn
    from app.pipeline import runner

    auth = await _login(client, codes, "a@example.com")
    await _shortlist(app_id, hr_user)
    fields = Fields(interest=True, start_date_text="Januari 2027", domicile="Bekasi",
                    expected_salary=Salary(raw="5 juta", min=5_000_000, max=None, kind="exact"))

    async def turn(c, name, history):
        return Turn(reply="Terima kasih, Kak. Jawaban lengkap.", fields=fields, corrections=[], escalate=False,
                    escalate_reason=None, opt_out=False), (10, 5)
    monkeypatch.setattr(candidate_chat, "_turn", turn)

    async def resume(application_id, action, by):  # the next step sends its follow-up right away
        await db.post_to_karir_chat("a@example.com", "Undangan wawancara: pilih jadwal", application_id)
    monkeypatch.setattr(runner, "resume", resume)
    await client.post("/karir/chat", json={"text": "minat, 5 juta, Bekasi, Januari"}, headers=auth)
    outs = [r["body"] for r in await _rows("a@example.com") if r["direction"] == "out" and r["via"] == "web"]
    assert outs[-2:] == ["Terima kasih, Kak. Jawaban lengkap.", "Undangan wawancara: pilih jadwal"]


async def test_hr_replies_in_the_karir_chat(client, codes, app_id, hr_user, as_user, sent_confirmations):
    await _shortlist(app_id, hr_user)  # links the candidate (a@example.com)
    auth = await _login(client, codes, "a@example.com")
    sent_before = len(codes)
    as_user(hr_user)
    r = await client.post(f"/applications/{app_id}/reply", json={"channel": "web", "text": "Halo Kak, dari tim HR."})
    assert r.status_code == 200
    got = (await client.get("/karir/chat", headers=auth)).json()["messages"]
    assert got[-1]["body"] == "Halo Kak, dari tim HR." and got[-1]["hr"] is True
    assert (await _rows("a@example.com"))[-1]["via"] == "web" and len(codes) == sent_before  # not mailed


async def test_hr_cannot_reply_in_the_chat_of_someone_who_never_logged_in(client, codes, app_id, hr_user, as_user, sent_confirmations):
    await _shortlist(app_id, hr_user)
    as_user(hr_user)
    r = await client.post(f"/applications/{app_id}/reply", json={"channel": "web", "text": "Halo"})
    assert r.status_code == 409
