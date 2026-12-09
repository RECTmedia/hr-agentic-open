import pytest

from app.ai.lane import lane
from app.ai.schemas import Checklist, ChecklistItem, Contact, CvScreen, ItemResult, Profile

CHECKLIST = Checklist(
    items=[
        ChecklistItem(id="m1", kind="must", text="Domisili Bekasi"),
        ChecklistItem(id="m2", kind="must", text="Lulusan SMA/SMK"),
        ChecklistItem(id="m3", kind="must", text="Bisa bahasa Inggris", inferred=True),
        ChecklistItem(id="n1", kind="nice", text="Bisa Excel"),
        ChecklistItem(id="e1", kind="experience", text="Pengalaman CS", min_years=1),
        ChecklistItem(id="i1", kind="interview", text="Komunikasi", interview_question="Ceritakan..."),
    ],
    excluded=[],
)


def _screen(rec="shortlist", **status) -> CvScreen:
    status = {"m1": "met", "m2": "met", "m3": "met", "n1": "not_met", "e1": "met"} | status
    return CvScreen(
        contact=Contact(name=None, email=None, phone=None),
        results=[ItemResult(item_id=i, status=s, evidence="x" if s in ("met", "partly") else None) for i, s in status.items() if s],
        gaps=[], recommendation=rec,
        profile=Profile(skills=[], years_experience=None, roles=[]),
    )


@pytest.mark.parametrize(
    ("screen", "error", "expected"),
    [
        (None, "unreadable", ("perlu_dicek", [])),  # rule 1
        (_screen(), "failed_checks", ("perlu_dicek", [])),  # rule 1 wins over a clean result
        (_screen(m1="not_met"), None, ("belum_memenuhi", ["m1"])),  # rule 2, whatever the AI says
        (_screen(m2="not_met", m1="not_met"), None, ("belum_memenuhi", ["m1", "m2"])),  # checklist order
        (_screen(m1="not_met", m2="unknown"), None, ("belum_memenuhi", ["m1"])),  # rule 2 before rule 3
        (_screen(m2="partly"), None, ("perlu_dicek", [])),  # rule 3
        (_screen(m2="unknown"), None, ("perlu_dicek", [])),  # rule 3
        (_screen(m2=None), None, ("perlu_dicek", [])),  # a missing must result counts as unknown
        (_screen(e1="partly"), None, ("perlu_dicek", [])),  # rule 4
        (_screen(e1=None), None, ("perlu_dicek", [])),  # rule 4, missing
        (_screen(rec="reject"), None, ("perlu_dicek", [])),  # rule 5
        (_screen(rec="maybe"), None, ("rekomendasi_kuat", [])),  # rule 6; nice items don't count
        (_screen(), None, ("rekomendasi_kuat", [])),
    ],
)
def test_lane_rules(screen, error, expected):
    assert lane(screen, CHECKLIST, error) == expected


def test_inferred_must_not_met_is_perlu_dicek():
    assert lane(_screen(m3="not_met"), CHECKLIST, None) == ("perlu_dicek", [])


def test_hr_must_not_met_is_belum_memenuhi_even_with_inferred_failed():
    assert lane(_screen(m1="not_met", m3="not_met"), CHECKLIST, None) == ("belum_memenuhi", ["m1"])
