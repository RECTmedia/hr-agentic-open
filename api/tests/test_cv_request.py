"""6 Dec 2026: screening finds the file is not a CV, so the candidate is asked once for their CV; the CV they send back
replaces the file and is screened again."""
from app import chat_apply, db, email, notify
from app.pipeline import graph, runner
from tests.test_cv_by_chat import PDF, _document, media, replies_off, stored, turns  # noqa: F401 (fixtures)
from tests.test_whatsapp import NUMBER, _with_phone, wa  # noqa: F401 (fixture)


def _not_a_cv(email_address="a@example.com"):
    o = _with_phone(email_address)
    o.screen.is_cv = False
    return o


async def _requested(app_id):
    return (await db.get_application(app_id))["cv_requested_at"]


async def test_not_a_cv_asks_the_candidate_once_on_every_channel(app_id, wa, screen_sequence, monkeypatch):  # noqa: F811
    mails = []

    async def send(to, subject, body, **_):
        mails.append((to, subject, body))
    monkeypatch.setattr(email, "send_email", send)
    screen_sequence(_not_a_cv())
    await runner.run_screening(app_id)
    app = await db.get_application(app_id)
    text = notify.cv_request_text("Ani", app["job_title"])
    assert wa == [(NUMBER, text)] and mails == [(["a@example.com"], f"CV untuk lamaran {app['job_title']}", text)]
    assert app["cv_requested_at"] is not None and app["decision_note"] == graph.CV_ASKED
    await graph._ask_for_cv(app_id)  # a re-run of the step: nothing goes out twice
    assert len(wa) == 1 and len(mails) == 1


async def test_without_a_contact_nothing_is_sent_and_hr_keeps_it(app_id, screen_sequence):
    o = _not_a_cv(None)
    o.screen.contact.phone = None
    screen_sequence(o)
    await runner.run_screening(app_id)
    app = await db.get_application(app_id)
    assert app["cv_requested_at"] is None and app["decision_note"].endswith("Berkas ini bukan CV; minta kandidat mengirim CV")


async def test_the_cv_sent_back_replaces_the_file_and_is_screened_again(
        client, app_id, wa, media, stored, turns, screen_sequence, monkeypatch):  # noqa: F811
    from tests.conftest import _screen
    screen_sequence(_not_a_cv(None), _screen())
    await runner.run_screening(app_id)
    assert await _requested(app_id) is not None
    later = []
    monkeypatch.setattr(runner, "resume_later", lambda *a: later.append(a))
    turns()  # the apply agent is not asked
    await _document(client, msg_id="cv2", filename="cv-baru.pdf")
    app = await db.get_application(app_id)
    assert wa[-1] == (NUMBER, chat_apply.CV_REPLACED.format(channel="WhatsApp"))
    assert stored == {app["cv_path"]: PDF} and app["cv_filename"] == "cv-baru.pdf" and app["cv_requested_at"] is None
    assert later == [(app_id, "rescreen", None)]
    await runner.resume(*later[0])
    assert (await db.get_application(app_id))["screen"]["is_cv"] is True


async def test_a_second_non_cv_gets_the_fixed_reply_and_the_request_stays_open(
        client, app_id, wa, media, stored, turns, screen_sequence, replies_off, monkeypatch):  # noqa: F811
    async def no(data, mime):
        return False
    screen_sequence(_not_a_cv(None))
    await runner.run_screening(app_id)
    await replies_off()  # the switch is about strangers: someone we asked still hears back
    monkeypatch.setattr(chat_apply, "looks_like_cv", no)
    turns()
    await _document(client, msg_id="shot", filename="screenshot.pdf")
    assert wa[-1] == (NUMBER, chat_apply.NOT_CV_CONTENT) and stored == {} and await _requested(app_id) is not None
