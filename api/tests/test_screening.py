import httpx
import openai
import pytest
from openai.types.chat import ChatCompletion

from app.ai import screening
from app.ai.schemas import Checklist, ChecklistItem, Contact, CvScreen, ItemResult, Profile
from tests.conftest import evaluation


def _item(kind, i, **kw):
    q = {"interview_question": "Ceritakan?"} if kind == "interview" else {}
    return ChecklistItem(id=f"{kind[0]}{i}", kind=kind, text=f"{kind} {i}", **q, **kw)


CHECKLIST = Checklist(items=[_item("must", 1), _item("nice", 1), _item("interview", 1)], excluded=[])


def _screen(results, ev="default"):
    return CvScreen(
        contact=Contact(name="A", email=None, phone=None),
        results=results,
        evaluation=evaluation() if ev == "default" else ev,
        gaps=[],
        recommendation="maybe",
        profile=Profile(skills=["excel"], years_experience=3, roles=["admin"]),
    )


GOOD = _screen([ItemResult(item_id="m1", status="met", evidence="Excel"), ItemResult(item_id="n1", status="unknown", evidence=None)])
BAD = _screen([ItemResult(item_id="m1", status="met", evidence=None), ItemResult(item_id="n1", status="unknown", evidence=None)])


class Stub:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    async def ainvoke(self, messages):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a.model_dump() if isinstance(a, CvScreen) else a  # the model's answer is data, as the real chain's would be


@pytest.fixture
def stub(monkeypatch):
    def install(*answers):
        s = Stub(*answers)
        monkeypatch.setattr(screening, "_screener", lambda: s)
        return s

    return install


def test_check_screen_flags_missing_evidence():
    problems = screening.check_screen(BAD, CHECKLIST)
    assert len(problems) == 1 and "m1" in problems[0]


def test_check_screen_flags_interview_item_scored():
    s = _screen(GOOD.results + [ItemResult(item_id="i1", status="met", evidence="x")])
    problems = screening.check_screen(s, CHECKLIST)
    assert len(problems) == 1 and "i1" in problems[0]


def test_check_screen_flags_unknown_id():
    s = _screen(GOOD.results + [ItemResult(item_id="zz", status="unknown", evidence=None)])
    problems = screening.check_screen(s, CHECKLIST)
    assert len(problems) == 1 and "unknown item" in problems[0]


async def test_unknown_item_id_is_not_echoed_in_detail(stub):
    cv_text = "Saya bekerja di PT Maju Jaya sebagai admin selama lima tahun " * 4
    bad = _screen(GOOD.results + [ItemResult(item_id=cv_text, status="unknown", evidence=None)])
    stub(bad, bad)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "failed_checks" and "PT Maju" not in outcome.detail


def test_check_screen_flags_missing_result():
    problems = screening.check_screen(_screen(GOOD.results[:1]), CHECKLIST)
    assert len(problems) == 1 and "n1" in problems[0]


def test_check_screen_valid_is_empty():
    assert screening.check_screen(GOOD, CHECKLIST) == []


async def test_retry_then_success(stub):
    s = stub(BAD, GOOD)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.screen is not None and outcome.error is None and s.calls == 2


async def test_two_invalid_answers_fail_checks(stub):
    s = stub(BAD, BAD)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "failed_checks" and outcome.screen is None and "m1" in outcome.detail and s.calls == 2


async def test_validation_error_fails_checks(stub):
    s = stub({"nope": 1}, {"nope": 1})
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "failed_checks" and outcome.screen is None and s.calls == 2


async def test_transport_error_is_unreadable(stub):
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://x"))
    s = stub(err, err)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "unreadable" and outcome.screen is None and s.calls == 2


async def test_screen_cv_client_construction_error_is_unreadable(monkeypatch):
    def boom():
        raise openai.OpenAIError("Missing credentials")

    monkeypatch.setattr(screening, "_screener", boom)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "unreadable" and outcome.screen is None and outcome.detail == "AI service unavailable"


def _completion():
    return ChatCompletion(id="x", created=0, model="m", object="chat.completion", choices=[])


@pytest.mark.parametrize(
    "err, detail",
    [
        (openai.LengthFinishReasonError(completion=_completion()), "cut off"),
        (openai.ContentFilterFinishReasonError(), "filtered"),
    ],
)
async def test_truncated_or_filtered_output_fails_checks(stub, err, detail):
    s = stub(err, err)
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome.error == "failed_checks" and outcome.screen is None and detail in outcome.detail and s.calls == 2


@pytest.mark.parametrize("err", [RuntimeError, ValueError, KeyError])
async def test_unexpected_exception_fails_checks_without_its_message(stub, caplog, err):
    cv_text = "Saya bekerja di PT Maju Jaya"  # langchain error text can carry the model message, which can quote the CV
    s = stub(err(cv_text), err(cv_text))
    outcome = await screening.screen_cv(b"%PDF", "application/pdf", CHECKLIST)
    assert outcome == (None, "failed_checks", err.__name__) and s.calls == 2
    assert "PT Maju" not in caplog.text


def test_prompt_tells_the_model_to_ignore_protected_attributes():
    for word in ("photo", "age", "gender", "religion", "marital status", "appearance", "height", "weight"):
        assert word in screening.SYSTEM_PROMPT


def test_check_screen_needs_an_evaluation():
    assert screening.check_screen(_screen(GOOD.results, ev=None), CHECKLIST) == ["no evaluation"]


def test_check_screen_flags_missing_part():
    ev = evaluation()
    ev.parts = ev.parts[:4]
    problems = screening.check_screen(_screen(GOOD.results, ev=ev), CHECKLIST)
    assert len(problems) == 1 and "part strategic" in problems[0]


def test_check_screen_flags_part_scored_twice():
    ev = evaluation()
    ev.parts.append(ev.parts[0])
    problems = screening.check_screen(_screen(GOOD.results, ev=ev), CHECKLIST)
    assert len(problems) == 1 and "part competency" in problems[0]


def test_scored_part_needs_quote():
    ev = evaluation()
    ev.parts[0].evidence = [" "]
    problems = screening.check_screen(_screen(GOOD.results, ev=ev), CHECKLIST)
    assert len(problems) == 1 and "competency" in problems[0]


@pytest.mark.parametrize(("state", "score", "ok"), [
    ("no_information", 3, False), ("insufficient_evidence", 2, False), ("relevant", None, False),
    ("no_information", None, True), ("insufficient_evidence", None, True),
    ("no_relevant_experience", 1, True), ("no_experience", 2, True), ("relevant", 4, True),
])
def test_experience_state_agrees_with_score(state, score, ok):
    ev = evaluation(state=state, experience=score)
    problems = screening.check_screen(_screen(GOOD.results, ev=ev), CHECKLIST)
    assert (problems == []) is ok, problems


def test_flexible_items_are_scored():
    cl = Checklist(items=CHECKLIST.items + [_item("flexible", 1)], excluded=[])
    problems = screening.check_screen(GOOD, cl)
    assert problems == ["no result for item f1"]
    assert "f1 [flexible]" in screening._checklist_text(cl)


def test_prompt_has_rubric():
    p = screening.SYSTEM_PROMPT
    assert "well above" in p and "NOT_ASSESSED" in p and "null" in p and "years" in p
    assert "skills_score" not in p


def test_the_model_must_return_an_evaluation():
    schema = screening.CvScreenOut.model_json_schema()
    assert "evaluation" in schema["required"]



def test_screener_asks_for_the_strict_schema(monkeypatch):
    seen = []
    monkeypatch.setattr(screening, "structured", lambda schema: seen.append(schema) or None)
    screening._screener()
    assert seen == [screening.CvScreenOut]
