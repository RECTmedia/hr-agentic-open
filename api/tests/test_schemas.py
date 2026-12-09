import pytest
from pydantic import ValidationError

from app.ai.llm import cv_content_block
from app.ai.schemas import Checklist, ChecklistItem, Contact, CvScreen, PartScore, Profile


def test_interview_item_needs_question():
    with pytest.raises(ValidationError):
        ChecklistItem(id="i1", kind="interview", text="Teliti")
    ok = ChecklistItem(id="i1", kind="interview", text="Teliti", interview_question="Ceritakan?")
    assert ok.interview_question == "Ceritakan?"


def _screen(**over):
    base = dict(
        contact=Contact(name=None, email=None, phone=None),
        results=[],
        skills_score=50,
        experience_score=50,
        gaps=[],
        recommendation="maybe",
        profile=Profile(skills=[], years_experience=None, roles=[]),
    )
    return CvScreen(**{**base, **over})


def test_part_score_bounded():
    _screen()
    PartScore(part="competency", score=None, evidence=[], reason="r")
    for bad in (0, 6):
        with pytest.raises(ValidationError):
            PartScore(part="competency", score=bad, evidence=["q"], reason="r")


def test_old_checklist_still_validates():
    c = Checklist.model_validate({"items": [{"id": "m1", "kind": "must", "text": "Excel", "min_years": None,
                                             "interview_question": None}], "excluded": []})
    assert c.seniority is None and c.items[0].inferred is False


def test_flexible_kind():
    assert ChecklistItem(id="f1", kind="flexible", text="S1 atau setara").kind == "flexible"


def test_cv_content_block_shapes():
    pdf = cv_content_block(b"x", "application/pdf")
    assert pdf["type"] == "file"
    assert pdf["file"]["filename"] == "cv.pdf"
    assert pdf["file"]["file_data"].startswith("data:application/pdf;base64,")
    img = cv_content_block(b"x", "image/png")
    assert img["type"] == "image_url"
    assert img["image_url"]["url"].startswith("data:image/png;base64,")


def test_cv_content_block_rejects_unsupported_mime():
    with pytest.raises(ValueError):
        cv_content_block(b"x", "text/plain")
