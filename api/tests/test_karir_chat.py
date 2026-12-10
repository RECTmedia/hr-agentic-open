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
