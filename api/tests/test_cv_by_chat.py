"""CV by chat (5 Dec 2026): someone with no waiting application sends a CV by WhatsApp or email, picks an open job
with the candidate agent, consents, and the application is screened like one from /karir. STOP, then MULAI, too."""
import httpx
import pytest

from app import chat_apply, db, inbound_email, storage, whatsapp
from app.chat_apply import ApplyTurn
from tests.conftest import _open_job
from tests.test_email_replies import PASS, SECRET as MAIL_SECRET, _mime, _post as _post_mail, _post_resend, mail, resend_inbox  # noqa: F401 (fixtures)
from tests.test_whatsapp import NUMBER, _event, _inbound, _post, wa  # noqa: F401 (fixture)

PDF = b"%PDF-1.4 a real-looking CV"


@pytest.fixture
def stored(monkeypatch):
    """CV files kept in memory instead of storage."""
    files = {}

    async def up(path, data, mime):
        files[path] = data

    async def rm(path):
        files.pop(path, None)

    async def down(path):
        return files.get(path, b"%PDF-1.4 test")  # screening's own CVs (the pipeline fixture's) are not in here
    monkeypatch.setattr(storage, "upload_cv", up)
    monkeypatch.setattr(storage, "remove_cv", rm)
    monkeypatch.setattr(storage, "download_cv", down)
    return files


@pytest.fixture
def media(monkeypatch):
    """OpenWA's media route answers with these bytes; the requested paths are recorded."""
    asked, body = [], {"data": PDF}

    def handler(request: httpx.Request):
        asked.append(request.url.path)
        return httpx.Response(200, content=body["data"], headers={"Content-Type": "application/pdf"})
    monkeypatch.setattr(whatsapp, "_http", httpx.MockTransport(handler))
    return asked, body


@pytest.fixture
def turns(monkeypatch):
    """The apply agent's next AI turns; a call with none left fails the test."""
    def _set(*items):
        it = iter(items)

        async def fake(jobs, pending, history, channel, **_):
            return next(it), (50, 10)
        monkeypatch.setattr(chat_apply, "_apply_turn", fake)
    return _set


def _t(action="none", job_number=None, reply="Baik, Kak.") -> ApplyTurn:
    return ApplyTurn(reply=reply, action=action, job_number=job_number)


async def _document(client, msg_id="d1", filename="cv-ani.pdf"):
    return await _post(client, _event("", msg_id, type="document", hasMedia=True, filename=filename))


async def _pending():
    return await db.pending_chat_cv("whatsapp", NUMBER)


async def test_a_whatsapp_document_is_downloaded_and_kept(client, wa, media, stored, turns):  # noqa: F811
    job = await _open_job()
    turns(_t("list_jobs", reply="Ini lowongan yang dibuka, Kak:"))
    r = await _document(client)
    assert r.json() == {"status": "ok"}
    asked, _ = media
    assert asked == [f"/api/sessions/{whatsapp.session_id()}/messages/6281234567890@c.us/d1/media"]
    p = await _pending()
    assert p["filename"] == "cv-ani.pdf" and p["mime"] == "application/pdf" and stored[p["storage_path"]] == PDF
    assert wa[-1][0] == NUMBER and "Finance Manager" in wa[-1][1] and job  # the code-made list follows the lead-in


async def test_a_file_that_is_not_a_cv_gets_a_fixed_reply(client, wa, media, stored, turns):  # noqa: F811
    _, body = media
    body["data"] = b"PK\x03\x04 a word file"
    turns()  # code answers, not the AI
    await _document(client, filename="cv.docx")
    assert await _pending() is None and stored == {}
    assert wa[-1] == (NUMBER, chat_apply.NOT_A_CV)


async def test_a_file_over_10_mb_gets_a_fixed_reply(client, wa, media, stored, turns, monkeypatch):  # noqa: F811
    from app import main
    monkeypatch.setattr(main, "MAX_CV_BYTES", 10)  # the test PDF is "too big"
    turns()
    await _document(client)
    assert await _pending() is None and wa[-1] == (NUMBER, chat_apply.TOO_BIG)


async def test_choosing_a_job_asks_consent_then_ya_applies(client, wa, media, stored, turns, pipeline):  # noqa: F811
    job = await _open_job()
    await _document(client)  # the default stub: AI unavailable, the careers link reply
    turns(_t("choose_job", 1))
    await _inbound(client, "saya mau lamar finance manager", "m2")
    assert "Balas YA" in wa[-1][1] and "Finance Manager" in wa[-1][1]
    assert (await _pending())["job_id"] is not None
    turns()  # "ya" is decided by code, never by the AI
    await _inbound(client, "Ya", "m3")
    async with db.pool.connection() as conn:
        app = await (await conn.execute("select id::text, source, contact_override, consent_at from applications where job_id = %s",
                                        (job,))).fetchone()
    assert app["source"] == "whatsapp" and app["contact_override"] == {"phone": NUMBER} and app["consent_at"] is not None
    assert "sudah kami terima" in wa[-1][1]
    assert await _pending() is None  # used
    async with db.pool.connection() as conn:
        linked = await (await conn.execute("select count(*) as n from whatsapp_messages where application_id = %s", (app["id"],))).fetchone()
    assert linked["n"] >= 2  # the CV and the yes are on the candidate's conversation


async def test_tidak_cancels_the_choice(client, wa, media, stored, turns):  # noqa: F811
    await _open_job()
    await _document(client)
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar yang finance", "m2")
    turns()
    await _inbound(client, "tidak", "m3")
    assert (await _pending())["job_id"] is None and "tidak jadi" in wa[-1][1]


async def test_without_a_cv_the_agent_asks_for_one(client, wa, turns):  # noqa: F811
    await _open_job()
    turns(_t("choose_job", 1))
    await _inbound(client, "mau lamar finance manager", "m1")
    assert "kirim CV" in wa[-1][1] and await _pending() is None


async def test_one_application_per_person_per_job(client, wa, media, stored, turns):  # noqa: F811
    job = await _open_job()
    await db.create_application(job, f"{job}/x.pdf", "x.pdf", "application/pdf", "karir", f"{job}:x", {"phone": NUMBER}, consent=True)
    await _document(client)
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar finance", "m2")
    reply = wa[-1][1]
    assert "CV tidak bisa diunggah lagi" in reply and "nomor WhatsApp ini" in reply and "sudah melamar" in reply
    assert (await _pending())["job_id"] is None


@pytest.mark.parametrize("prior_stage", ["withdrawn", "rejected"])
async def test_withdrawn_or_rejected_application_allows_reuploading_cv(client, wa, media, stored, turns, pipeline, prior_stage):  # noqa: F811
    job = await _open_job()
    prior = await db.create_application(job, f"{job}/old.pdf", "old.pdf", "application/pdf", "whatsapp", None, {"phone": NUMBER}, consent=True)
    await db.set_stage(prior, prior_stage, None)
    await _document(client, msg_id="cv2")
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar finance lagi", "m2")
    assert "Balas YA untuk setuju" in wa[-1][1]
    turns()
    await _inbound(client, "ya", "m3")
    assert "sudah kami terima" in wa[-1][1]
    async with db.pool.connection() as conn:
        n = (await (await conn.execute("select count(*) as n from applications where job_id = %s", (job,))).fetchone())["n"]
    assert n == 2


async def test_unannounced_rejection_still_blocks_reapplying(client, wa, media, stored, turns):  # noqa: F811
    job = await _open_job()
    prior = await db.create_application(job, f"{job}/old.pdf", "old.pdf", "application/pdf", "whatsapp", None, {"phone": NUMBER}, consent=True)
    await db.set_stage(prior, "rejected_pending", None)
    await _document(client, msg_id="cv2")
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar finance lagi", "m2")
    assert "CV tidak bisa diunggah lagi" in wa[-1][1] and (await _pending())["job_id"] is None


async def test_a_closed_job_cannot_be_applied_to(client, wa, media, stored, turns):  # noqa: F811
    job = await _open_job()
    await _document(client)
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar finance", "m2")
    await db.close_job(job)
    turns()
    await _inbound(client, "ya", "m3")
    assert "sudah ditutup" in wa[-1][1]
    async with db.pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from applications where job_id = %s", (job,))).fetchone())["n"] == 0


async def test_stop_then_mulai(client, wa, turns):  # noqa: F811
    await _inbound(client, "STOP", "m1")
    assert await db.opted_out(NUMBER)
    turns()  # opted out: no AI turn, no reply
    n = len(wa)
    await _inbound(client, "halo, ada lowongan?", "m2")
    assert len(wa) == n
    await _inbound(client, "mulai", "m3")
    assert not await db.opted_out(NUMBER) and "bisa menerima pesan" in wa[-1][1]
    async with db.pool.connection() as conn:
        row = await (await conn.execute("select opted_in_at from candidates where phone_e164 = %s", (NUMBER,))).fetchone()
    assert row["opted_in_at"] is not None
    turns(_t(reply="Halo Kak, mau lihat lowongan?"))
    await _inbound(client, "halo", "m4")
    assert wa[-1][1] == "Halo Kak, mau lihat lowongan?"


async def test_mulai_inside_a_sentence_is_not_an_opt_in(client, wa, turns):  # noqa: F811
    await _inbound(client, "STOP", "m1")
    await _inbound(client, "mulai kerja kapan?", "m2")
    assert await db.opted_out(NUMBER)


async def test_replies_off_in_settings_keeps_the_agent_quiet(client, wa, turns, as_user, hr_user):  # noqa: F811
    as_user(hr_user)
    await client.put("/settings/inbox", json={"reply": False})
    turns()
    await _inbound(client, "ada lowongan?", "m1")
    assert wa == []


async def test_no_daily_reply_cap(client, wa, turns):  # noqa: F811
    turns(*[_t(reply=f"balasan {i}") for i in range(35)])
    for i in range(35):
        await _inbound(client, f"halo {i}", f"m{i}")
    assert len(wa) == 35


def _mail_with_pdf(sender="ani@example.com", msg_id="<cv1@mail.example>", verdict=PASS) -> bytes:
    boundary = "b1"
    import base64
    pdf = base64.b64encode(PDF).decode()
    return (f"{verdict}From: Ani <{sender}>\r\nTo: balasan@rectmedia.my.id\r\nSubject: Lamaran\r\nMessage-ID: {msg_id}\r\n"
            f"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary={boundary}\r\n\r\n"
            f"--{boundary}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nBerikut CV saya\r\n"
            f"--{boundary}\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"cv-ani.pdf\"\r\n"
            f"Content-Transfer-Encoding: base64\r\n\r\n{pdf}\r\n--{boundary}--\r\n").encode()


def test_an_email_attachment_is_read_as_the_cv():
    mail = inbound_email.parse_mime(_mail_with_pdf())
    assert mail["text"] == "Berikut CV saya" and mail["cv"] == {"filename": "cv-ani.pdf", "data": PDF}


async def test_a_verified_email_with_a_cv_is_kept(client, mail, stored, turns):  # noqa: F811
    turns(_t(reply="Terima kasih, CV sudah kami terima."))
    r = await _post_mail(client, _mail_with_pdf())
    assert r.status_code == 200
    p = await db.pending_chat_cv("email", "ani@example.com")
    assert p is not None and p["filename"] == "cv-ani.pdf"


async def test_an_unverified_email_cv_is_not_kept(client, mail, stored, turns):  # noqa: F811
    turns()
    await _post_mail(client, _mail_with_pdf(verdict=""))
    assert await db.pending_chat_cv("email", "ani@example.com") is None and stored == {}


async def test_an_email_cv_over_10_mb_gets_a_fixed_reply(client, mail, stored, turns, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inbound_email, "MAX_CV_BYTES", 10)
    turns()
    await _post_mail(client, _mail_with_pdf())
    assert await db.pending_chat_cv("email", "ani@example.com") is None
    assert mail[-1][0] == "ani@example.com" and mail[-1][2].startswith(chat_apply.TOO_BIG)


async def test_an_email_over_the_size_limit_still_gets_the_fixed_reply(client, mail, stored, turns, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inbound_email, "MAX_RAW", 200)  # headers fit, the whole message does not
    turns()
    await _post_mail(client, _mail_with_pdf())
    assert mail[-1][0] == "ani@example.com" and mail[-1][2].startswith(chat_apply.TOO_BIG)


async def test_an_oversized_email_from_an_unverified_sender_gets_nothing(client, mail, turns, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inbound_email, "MAX_RAW", 200)
    turns()
    await _post_mail(client, _mail_with_pdf(verdict=""))
    assert mail == []


async def test_a_cv_through_resend_is_kept(client, mail, resend_inbox, stored, turns):  # noqa: F811
    inbox, forwarded = resend_inbox
    inbox["em_cv"] = (_mail_with_pdf(), {"dkim": "pass", "dmarc": "pass"})
    turns(_t(reply="Terima kasih, CV sudah kami terima."))
    assert (await _post_resend(client, "em_cv")).json() == {"status": "ok"}
    p = await db.pending_chat_cv("email", "ani@example.com")
    assert p is not None and p["filename"] == "cv-ani.pdf" and stored[p["storage_path"]] == PDF
    assert len(forwarded) == 1  # HR still gets the original, attachment included


async def test_an_oversized_email_through_resend_gets_the_fixed_reply(client, mail, resend_inbox, stored, turns, monkeypatch):  # noqa: F811
    inbox, _ = resend_inbox
    inbox["em_big"] = (_mail_with_pdf(), {"dkim": "pass", "dmarc": "pass"})
    monkeypatch.setattr(inbound_email, "MAX_RAW", 200)  # _download hands over only the start, as for a real big email
    turns()
    await _post_resend(client, "em_big")
    assert await db.pending_chat_cv("email", "ani@example.com") is None
    assert mail[-1][0] == "ani@example.com" and mail[-1][2].startswith(chat_apply.TOO_BIG)


async def test_unused_cvs_are_deleted_after_7_days(db_pool, stored):
    stored["chat/old"] = PDF
    await db.add_chat_cv("whatsapp", NUMBER, "chat/old", "application/pdf", "cv.pdf", "x1")
    async with db.pool.connection() as conn:
        await conn.execute("update chat_cvs set created_at = now() - interval '8 days'")
    assert await chat_apply.purge() == 1
    assert stored == {} and await _pending() is None


@pytest.fixture
def replies_off(client, as_user, hr_user):
    async def _off():
        as_user(hr_user)
        assert (await client.put("/settings/inbox", json={"reply": False})).status_code == 200
    return _off


async def test_switch_off_a_strangers_cv_is_neither_kept_nor_answered(client, wa, media, stored, turns, replies_off):  # noqa: F811
    await replies_off()
    turns()
    await _document(client)
    assert await _pending() is None and stored == {} and wa == []


async def test_switch_off_a_strangers_bad_file_gets_no_reply(client, wa, media, stored, turns, replies_off):  # noqa: F811
    _, body = media
    body["data"] = b"PK\x03\x04 a word file"
    await replies_off()
    turns()
    await _document(client, filename="cv.docx")
    assert wa == []


async def test_switch_off_a_waiting_candidate_still_hears_about_a_bad_file(client, app_id, hr_user, wa, media, stored, turns,  # noqa: F811
                                                                          replies_off, screen_sequence):
    from tests.test_whatsapp import _asked
    await _asked(app_id, hr_user, screen_sequence)  # asked to confirm: the switch is not about them
    _, body = media
    body["data"] = b"PK\x03\x04 a word file"
    await replies_off()
    turns()
    await _document(client, filename="cv.docx")
    assert wa[-1] == (NUMBER, chat_apply.NOT_A_CV) and stored == {}


async def test_switch_off_an_email_cv_is_not_kept(client, mail, stored, turns, replies_off):  # noqa: F811
    await replies_off()
    turns()
    await _post_mail(client, _mail_with_pdf())
    assert await db.pending_chat_cv("email", "ani@example.com") is None and stored == {} and mail == []


@pytest.fixture
def profile_reader(monkeypatch):
    """The AI that reads a kept CV's profile, stubbed."""
    from app.ai.schemas import Profile
    seen = []

    async def fake(data, mime):
        seen.append((data, mime))
        return "Ani Lestari", Profile(skills=["Excel", "SAP"], years_experience=4, roles=["Staf Akuntansi"])
    monkeypatch.setattr(chat_apply, "_read_profile", fake)
    return seen


async def test_a_new_cv_is_followed_by_the_keep_question_once(client, wa, media, stored, turns):  # noqa: F811
    turns(_t(reply="Terima kasih, Kak."), _t(reply="Baik, Kak."))
    await _document(client)
    assert wa[-1][1].startswith("Terima kasih, Kak.") and chat_apply.KEEP_ASK in wa[-1][1]
    await _inbound(client, "oke", "m2")
    assert chat_apply.KEEP_ASK not in wa[-1][1]


async def test_simpan_keeps_the_cv_with_its_profile(client, wa, media, stored, turns, profile_reader):  # noqa: F811
    await _document(client)
    turns()  # SIMPAN is decided by code
    await _inbound(client, "Simpan", "m2")
    assert "kami simpan" in wa[-1][1] and profile_reader == [(PDF, "application/pdf")]
    async with db.pool.connection() as conn:
        k = await (await conn.execute("select keep, candidate_id::text, profile from chat_cvs")).fetchone()
        c = await (await conn.execute("select name, profile, phone_e164 from candidates where id = %s", (k["candidate_id"],))).fetchone()
    assert k["keep"] is True and k["profile"]["skills"] == ["Excel", "SAP"]
    assert c["phone_e164"] == NUMBER and c["name"] == "Ani Lestari" and c["profile"]["years_experience"] == 4
    async with db.pool.connection() as conn:
        await conn.execute("update chat_cvs set created_at = now() - interval '30 days'")
    assert await chat_apply.purge() == 0 and stored  # kept CVs are never purged


async def test_simpan_without_a_cv_asks_for_one(client, wa, turns):  # noqa: F811
    turns()
    await _inbound(client, "simpan", "m1")
    assert "kirim CV" in wa[-1][1]


async def test_a_kept_cv_is_in_the_talent_pool_and_can_be_added_to_a_job(client, wa, media, stored, turns, profile_reader):  # noqa: F811
    from app.chat import queries
    job = await _open_job()
    await _document(client)
    turns()
    await _inbound(client, "SIMPAN", "m2")
    pool = await queries.talent_pool(job, "sap", None)
    assert [p["name"] for p in pool] == ["Ani Lestari"] and pool[0]["job_title"] is None
    cv = (await queries.past_candidates([pool[0]["candidate_id"]]))[pool[0]["candidate_id"]]
    assert cv["cv_filename"] == "cv-ani.pdf" and stored[cv["cv_path"]] == PDF


async def test_hapus_deletes_kept_cvs(client, wa, media, stored, turns, profile_reader):  # noqa: F811
    await _document(client)
    turns()
    await _inbound(client, "simpan", "m2")
    await _inbound(client, "HAPUS", "m3")
    assert stored == {} and "sudah kami hapus" in wa[-1][1]
    async with db.pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from chat_cvs")).fetchone())["n"] == 0
        c = await (await conn.execute("select profile from candidates where phone_e164 = %s", (NUMBER,))).fetchone()
    assert c["profile"] is None  # no application of theirs needs it


async def test_ya_to_an_application_also_keeps_the_cv(client, wa, media, stored, turns, pipeline):  # noqa: F811
    await _open_job()
    await _document(client)
    turns(_t("choose_job", 1))
    await _inbound(client, "lamar finance", "m2")
    assert "lowongan lain" in wa[-1][1]  # the consent says so
    turns()
    await _inbound(client, "ya", "m3")
    async with db.pool.connection() as conn:
        assert (await (await conn.execute("select keep from chat_cvs")).fetchone())["keep"] is True


async def _known_candidate() -> str:
    """An application whose candidate has this WhatsApp number (screening links them; here, by hand)."""
    job = await _open_job()
    app = await db.create_application(job, f"{job}/x.pdf", "x.pdf", "application/pdf", "karir", f"{job}:x", {"phone": NUMBER}, consent=True)
    async with db.pool.connection() as conn:
        cid = (await (await conn.execute("insert into candidates (name, phone_e164) values ('Alya', %s) returning id", (NUMBER,))).fetchone())["id"]
    await db.set_candidate(app, str(cid))
    return app


async def test_a_candidate_further_along_gets_an_answer_that_knows_their_application(client, wa, monkeypatch):  # noqa: F811
    """6 Dec 2026: no keyword gate. "Cs semarang" after a job list is answered, and the agent sees the application."""
    await _known_candidate()
    seen = {}

    async def fake(jobs, pending, history, channel, applications=None, **_):
        seen["applications"] = applications
        return _t(reply="Lamaran Kakak untuk Finance Manager sedang ditinjau tim HR."), (50, 10)
    monkeypatch.setattr(chat_apply, "_apply_turn", fake)
    await _inbound(client, "Cs semarang", "k1")
    assert wa[-1][1] == "Lamaran Kakak untuk Finance Manager sedang ditinjau tim HR."
    assert [(a["job_title"], a["stage"]) for a in seen["applications"]] == [("Finance Manager", "screening")]


async def test_replies_off_keeps_a_known_candidate_unanswered_too(client, wa, turns, replies_off):  # noqa: F811
    await _known_candidate()
    await replies_off()
    turns()
    before = len(wa)
    await _inbound(client, "lowongan apa saja?", "k2")
    assert len(wa) == before


def test_a_candidate_hears_their_status_in_plain_words_and_never_an_unannounced_rejection():
    lines = chat_apply._application_lines([
        {"job_title": "Admin Gudang", "stage": "rejected_pending", "interview_at": None},
        {"job_title": "Customer Service", "stage": "needs_review", "interview_at": None},
    ])
    assert lines == "- Admin Gudang: sedang ditinjau tim HR\n- Customer Service: sedang ditinjau tim HR"
    assert chat_apply._application_lines([]) == "(belum ada lamaran)"


async def test_email_follows_the_same_rule_a_known_candidate_is_answered_with_their_applications(client, mail, monkeypatch):  # noqa: F811
    job = await _open_job()
    app = await db.create_application(job, f"{job}/y.pdf", "y.pdf", "application/pdf", "karir", f"{job}:y", {"email": "ani@example.com"}, consent=True)
    async with db.pool.connection() as conn:
        cid = (await (await conn.execute("insert into candidates (name, email) values ('Ani', 'ani@example.com') returning id")).fetchone())["id"]
    await db.set_candidate(app, str(cid))
    seen = {}

    async def fake(jobs, pending, history, channel, applications=None, **_):
        seen["applications"] = applications
        return _t(reply="Lamaran Kakak sedang ditinjau tim HR."), (50, 10)
    monkeypatch.setattr(chat_apply, "_apply_turn", fake)
    assert (await _post_mail(client, _mime("Cs semarang", sender="ani@example.com", msg_id="<k3@mail.example>"))).status_code == 200
    assert mail[-1][0] == "ani@example.com" and mail[-1][2].startswith("Lamaran Kakak sedang ditinjau tim HR.")
    assert [(a["job_title"], a["stage"]) for a in seen["applications"]] == [("Finance Manager", "screening")]


async def test_a_file_that_is_not_a_cv_is_not_kept_and_the_person_is_asked_for_their_cv(client, wa, media, stored, turns, monkeypatch):  # noqa: F811
    async def not_a_cv(data, mime):
        return False
    monkeypatch.setattr(chat_apply, "looks_like_cv", not_a_cv)
    turns()
    await _document(client, filename="screenshot.pdf")
    assert wa[-1][1] == chat_apply.NOT_CV_CONTENT and await _pending() is None and stored == {}
