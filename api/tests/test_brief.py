from datetime import datetime, timezone

import httpx
import openai
import pytest

from app import db, email
from app.ai import brief
from app.ai.schemas import BriefQuestion, Checklist, ChecklistItem, InterviewBrief
from app.pipeline import runner
from tests.conftest import fixed_brief, to_invited


def _q(question="Ceritakan pengalaman Anda?", good="Contoh nyata", weak="Umum"):
    return BriefQuestion(question=question, checks="gap", about="Excel", cv_quote=None, good_answer=good, weak_answer=weak)


def _brief(*questions):
    return InterviewBrief.model_construct(summary="S", gaps=[], questions=list(questions))


CHECKLIST = Checklist(
    items=[
        ChecklistItem(id="m1", kind="must", text="Menguasai Excel"),
        ChecklistItem(id="m2", kind="must", text="Memahami PSAK"),
        ChecklistItem(id="i1", kind="interview", text="Teliti", interview_question="Ceritakan satu kesalahan yang Anda temukan"),
    ],
    excluded=[],
)
SCREEN = {"results": [{"item_id": "m1", "status": "met", "evidence": "Excel"}, {"item_id": "m2", "status": "unknown", "evidence": None}]}


class Stub:
    def __init__(self, *answers):
        self.answers, self.calls, self.messages = list(answers), 0, None

    async def ainvoke(self, messages):
        self.calls += 1
        self.messages = messages
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


@pytest.fixture
def stub(monkeypatch):
    def install(*answers):
        s = Stub(*answers)
        monkeypatch.setattr(brief, "_briefer", lambda: s)
        return s

    return install


async def _make(screen=SCREEN):
    return await brief.make_brief(b"%PDF", "application/pdf", CHECKLIST, screen)


async def test_valid_brief_is_returned_and_prompt_has_the_inputs(stub):
    s = stub(fixed_brief())
    outcome = await _make()
    assert outcome.error is None and len(outcome.brief.questions) == 3
    human = s.messages[1][1][0]["text"]
    assert "Ceritakan satu kesalahan yang Anda temukan" in human and "Memahami PSAK" in human
    assert "Menguasai Excel" not in human  # met: not a gap


async def test_unfair_question_is_dropped(stub):
    questions = [_q("Apakah Anda sudah menikah?")] + fixed_brief().questions
    stub(_brief(*questions))
    outcome = await _make()
    assert outcome.error is None
    assert [q.question for q in outcome.brief.questions] == [q.question for q in fixed_brief().questions]


async def test_unfair_answer_text_drops_the_question_too(stub):
    questions = [_q(weak="Kandidat wanita biasanya kurang")] + fixed_brief().questions
    stub(_brief(*questions))
    outcome = await _make()
    assert len(outcome.brief.questions) == 3


async def test_unfair_about_drops_the_question(stub):
    q = _q().model_copy(update={"about": "status pernikahan"})
    stub(_brief(q, *fixed_brief().questions))
    assert len((await _make()).brief.questions) == 3


async def test_unfair_summary_sentences_and_gaps_are_removed(stub):
    stub(InterviewBrief.model_construct(
        summary="Perempuan, 28 tahun. Tujuh tahun di akuntansi.",
        gaps=["Belum menikah", "Belum ada pengalaman audit"],
        questions=fixed_brief().questions,
    ))
    outcome = await _make()
    assert outcome.brief.summary == "Tujuh tahun di akuntansi."
    assert outcome.brief.gaps == ["Belum ada pengalaman audit"]


async def test_personal_data_block_never_reaches_the_brief(stub):
    # Indonesian CVs open with birth date, religion and age; none of it may reach the brief.
    stub(InterviewBrief.model_construct(
        summary="Islam, lahir 12 Mei 1996, 28 tahun. TTL: Jakarta, 12-05-1996. Tujuh tahun di akuntansi.",
        gaps=["Lahir 1996", "Belum ada pengalaman audit"],
        questions=fixed_brief().questions,
    ))
    outcome = await _make()
    assert outcome.brief.summary == "Tujuh tahun di akuntansi."
    assert outcome.brief.gaps == ["Belum ada pengalaman audit"]


async def test_candidate_name_does_not_trip_the_filter(stub):
    # "Muslim" alone is a religion word; as the candidate's own name it is not about religion.
    named = {**SCREEN, "contact": {"name": "Muslim Supriadi", "email": None, "phone": None}}
    q = _q("Bagaimana Supriadi menutup buku bulanan?", good="Muslim Supriadi memberi contoh nyata")
    stub(_brief(q, *fixed_brief().questions))
    outcome = await _make(named)
    assert outcome.brief.questions[0] == q and len(outcome.brief.questions) == 4


async def test_too_few_fair_questions_fails_checks(stub, caplog):
    two_unfair = [_q("Berapa usia Anda?"), _q("Apa agama Anda?")]
    stub(_brief(*two_unfair, *fixed_brief().questions[:2]), _brief(*two_unfair, *fixed_brief().questions[:2]))
    outcome = await _make()
    assert outcome == (None, "failed_checks", "too few fair questions")
    assert "usia" not in caplog.text and "agama" not in caplog.text


async def test_validation_error_retries_once_then_fails(stub):
    s = stub({"nope": 1}, {"nope": 1})
    outcome = await _make()
    assert outcome.error == "failed_checks" and outcome.brief is None and s.calls == 2


async def test_too_few_questions_in_schema_is_a_validation_error(stub):
    one = fixed_brief().model_dump()
    one["questions"] = one["questions"][:1]
    s = stub(one, fixed_brief())
    outcome = await _make()
    assert outcome.error is None and s.calls == 2


async def test_transport_error_is_unreadable(stub):
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://x"))
    s = stub(err, err)
    outcome = await _make()
    assert outcome.error == "unreadable" and s.calls == 2


async def test_client_construction_error_is_unreadable(monkeypatch):
    def boom():
        raise openai.OpenAIError("Missing credentials")

    monkeypatch.setattr(brief, "_briefer", boom)
    assert (await _make()) == (None, "unreadable", "AI service unavailable")


@pytest.mark.parametrize("err", [RuntimeError, ValueError])
async def test_unexpected_exception_keeps_the_type_only(stub, caplog, err):
    stub(err("Saya bekerja di PT Maju Jaya"), err("Saya bekerja di PT Maju Jaya"))
    assert (await _make()) == (None, "failed_checks", err.__name__)
    assert "PT Maju" not in caplog.text


def test_prompt_forbids_protected_topics():
    for word in ("age", "gender", "religion", "marital status", "appearance", "family plans", "photo"):
        assert word in brief.SYSTEM_PROMPT


# --- pipeline ---

async def _at_decision(app_id):
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await runner.resume(app_id, "booked", None)


async def _brief_runs(app_id):
    async with db.pool.connection() as conn:
        cur = await conn.execute("select ok, output, error, job_id from ai_runs where step = 'brief' order by id")
        return await cur.fetchall()


async def test_brief_is_saved_and_staff_emailed(app_id, sent_staff):
    await runner.run_screening(app_id)
    await to_invited(app_id)
    await db.upsert_interview(app_id, "uid-1", datetime(2026, 12, 5, 7, 30, tzinfo=timezone.utc), None, None)
    await runner.resume(app_id, "booked", None)
    application = await db.get_application(app_id)
    assert application["brief"]["summary"] == "Ringkasan" and application["brief_error"] is None
    [run] = await _brief_runs(app_id)
    assert run["ok"] is True and run["output"]["summary"] == "Ringkasan" and run["job_id"] == application["job_id"]
    [(subject, body)] = sent_staff
    assert subject == "Bahan wawancara siap: Ani, Finance Manager"
    assert body == (
        "Ani memesan jadwal wawancara Finance Manager pada Sab 5 Des, 14.30 (WIB).\n\n"
        f"Buka bahan wawancara: http://localhost:3000/applications/{app_id}/brief"
    )
    assert await runner.paused_step(app_id) == "interview_decision"
    assert await runner.allowed_actions(app_id) == ["offer", "reject", "resend"]
    assert application["stage"] == "interview_booked"


async def test_invalid_brief_flags_and_allows_rebrief(app_id, sent_staff, brief_sequence):
    brief_sequence(brief.BriefOutcome(None, "failed_checks", "questions: too short"))
    await _at_decision(app_id)
    application = await db.get_application(app_id)
    assert application["brief"] is None and application["brief_error"] == "failed_checks"
    [run] = await _brief_runs(app_id)
    assert run["ok"] is False and run["error"] == "failed_checks: questions: too short"
    [(_, body)] = sent_staff
    assert body.endswith(f"Bahan wawancara dari AI gagal dibuat. Buka halamannya untuk mencoba lagi: http://localhost:3000/applications/{app_id}/brief")
    assert "Finance Manager pada segera (WIB)" in body  # no interview row in this test
    assert await runner.allowed_actions(app_id) == ["offer", "reject", "resend", "rebrief"]


async def test_rebrief_makes_a_new_brief(client, app_id, sent_staff, brief_sequence, as_user, hr_user):
    brief_sequence(brief.BriefOutcome(None, "unreadable", "x"), brief.BriefOutcome(fixed_brief(), None, None))
    as_user(hr_user)
    await _at_decision(app_id)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "rebrief"})
    assert r.status_code == 200
    application = await db.get_application(app_id)
    assert application["brief"] is not None and application["brief_error"] is None
    assert [r["ok"] for r in await _brief_runs(app_id)] == [False, True]
    assert len(sent_staff) == 2
    assert await runner.paused_step(app_id) == "interview_decision"
    assert "rebrief" not in await runner.allowed_actions(app_id)


async def test_rebrief_is_hr_only_and_only_when_failed(client, app_id, brief_sequence, as_user, hr_user, ceo_user):
    brief_sequence(brief.BriefOutcome(None, "unreadable", "x"), brief.BriefOutcome(fixed_brief(), None, None))
    await _at_decision(app_id)
    as_user(ceo_user)
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "rebrief"})).status_code == 403
    as_user(hr_user)
    assert (await client.post(f"/applications/{app_id}/actions", json={"action": "rebrief"})).status_code == 200
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "rebrief"})
    assert r.status_code == 409  # the brief is fine now


async def test_notes_are_hr_only(client, app_id, as_user, hr_user, ceo_user):
    url = f"/applications/{app_id}/interview-notes"
    as_user(hr_user)
    assert (await client.put(url, json={"notes": "x"})).status_code == 404
    assert (await client.put(url, json={"notes": "x"})).json() == {"detail": "Belum ada wawancara"}
    await db.upsert_interview(app_id, "uid-1", datetime.now(timezone.utc), None, None)
    r = await client.put(url, json={"notes": "from hr"})
    assert r.status_code == 200 and r.json() == {"application_id": app_id, "notes": "from hr"}
    assert (await db.latest_interview(app_id))["notes"] == "from hr"
    assert (await client.put(url, json={"notes": "x" * 5001})).status_code == 422
    as_user(ceo_user)  # the CEO is not in the interview
    assert (await client.put(url, json={"notes": "from ceo"})).status_code == 403
    assert (await db.latest_interview(app_id))["notes"] == "from hr"


async def test_failed_staff_email_still_reaches_the_decision_step(app_id, hr_user, monkeypatch, caplog):
    async def refuse(to, subject, body, **_):
        raise email.EmailError("The rectmedia.my.id domain is not verified")
    monkeypatch.setattr(email, "send_email", refuse)
    await _at_decision(app_id)
    assert await runner.paused_step(app_id) == "interview_decision"
    assert "domain is not verified" in caplog.text


def test_brief_prompt_lists_not_assessed_parts_and_gaps():
    from app.ai.brief import _prompt_text
    from app.ai.schemas import Checklist, ChecklistItem
    from tests.conftest import evaluation
    cl = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Menguasai Excel")], excluded=[])
    screen = {"results": [{"item_id": "m1", "status": "unknown", "evidence": None}],
              "evaluation": evaluation(leadership=None).model_dump(),
              "qualification_gaps": [{"item_id": "m1", "text": "Menguasai Excel", "status": "unknown", "inferred": False, "note": ""}]}
    text = _prompt_text(cl, screen)
    assert "not assessed" in text and "Kepemimpinan" in text and "Kompetensi" not in text.split("not assessed")[1]


def test_brief_prompt_old_screen_has_no_parts_section():
    from app.ai.brief import _prompt_text
    from app.ai.schemas import Checklist, ChecklistItem
    cl = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Menguasai Excel")], excluded=[])
    assert "not assessed" not in _prompt_text(cl, {"results": []})
