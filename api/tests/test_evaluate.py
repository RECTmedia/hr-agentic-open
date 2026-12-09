import pytest
from pydantic import ValidationError

from app.ai.evaluate import DEFAULT_WEIGHTS, Weights, eligibility, hold_reason, qualification_gaps, score, weights_for
from app.ai.schemas import PARTS, Checklist, ChecklistItem


def ev(**scores):  # part -> score or None
    return {"parts": [{"part": p, "score": scores.get(p), "evidence": ["q"] if scores.get(p) else [], "reason": "r"} for p in PARTS],
            "experience_state": "relevant", "strengths": [], "development_areas": [], "potential": "normal", "potential_reason": ""}


def test_defaults_sum_to_100():
    assert all(sum(w.model_dump().values()) == 100 for w in DEFAULT_WEIGHTS.values())
    assert DEFAULT_WEIGHTS["manager"].model_dump() == {"competency": 35, "experience": 20, "ownership": 15, "leadership": 20, "strategic": 10}
    assert DEFAULT_WEIGHTS["junior"].model_dump() == {"competency": 70, "experience": 10, "ownership": 10, "leadership": 0, "strategic": 10}


def test_bad_weights_refused():
    with pytest.raises(ValidationError):
        Weights(competency=50, experience=20, ownership=15, leadership=0, strategic=0)
    with pytest.raises(ValidationError):
        Weights(competency=110, experience=-10, ownership=0, leadership=0, strategic=0)


def test_score_all_assessed():  # mid 60/20/15/0/5; leadership weight 0 is ignored
    assert score(ev(competency=4, experience=3, ownership=3, leadership=5, strategic=2), weights_for("mid", None)) == (71, 100)


def test_score_partly_assessed():
    assert score(ev(competency=4), weights_for("mid", None)) == (80, 60)


def test_score_nothing_assessed():
    assert score(ev(leadership=5), weights_for("mid", None)) == (None, 0)
    assert score(None, weights_for("mid", None)) == (None, 0)


def test_weights_for_fallbacks():
    assert weights_for(None, None) == DEFAULT_WEIGHTS["mid"]
    assert weights_for("senior", None) == DEFAULT_WEIGHTS["senior"]
    w = weights_for("senior", {"competency": 100, "experience": 0, "ownership": 0, "leadership": 0, "strategic": 0})
    assert w.competency == 100


CL = Checklist(items=[ChecklistItem(id="m1", kind="must", text="A"), ChecklistItem(id="m2", kind="must", text="B", inferred=True),
                      ChecklistItem(id="n1", kind="nice", text="C")], excluded=[])


def test_eligibility():
    assert eligibility(CL, {"m1": "met", "m2": "met", "n1": "not_met"}) == "memenuhi"
    assert eligibility(CL, {"m1": "met", "m2": "not_met"}) == "perlu_dicek"
    assert eligibility(CL, {"m1": "not_met", "m2": "met"}) == "belum_memenuhi"
    assert eligibility(CL, {"m1": "unknown", "m2": "met"}) == "perlu_dicek"
    assert eligibility(CL, {"m2": "met"}) == "perlu_dicek"  # no result counts as unknown


def test_qualification_gaps_note_inferred():
    gaps = qualification_gaps(CL, {"m1": "partly", "m2": "not_met"})
    assert [g["item_id"] for g in gaps] == ["m1", "m2"]
    assert gaps[0]["note"] == "" and gaps[0]["status"] == "partly"
    assert gaps[1]["note"] == "Syarat ini disimpulkan AI dari teks lowongan; mohon HR pastikan." and gaps[1]["inferred"]


def test_hold_reason():
    w = weights_for("manager", None)
    assert hold_reason(70, 80, ev(), w, 60, 60) is None
    r = hold_reason(52, 45, ev(competency=3, experience=3), w, 60, 60)
    assert r.startswith("Skor 52 · bobot dinilai 45%")
    assert "kepemimpinan" in r and "kompetensi" not in r
    assert hold_reason(None, 0, ev(), w, 60, 60).startswith("Belum ada skor")
    assert hold_reason(70, 50, ev(), w, 60, 60).startswith("Skor 70 · bobot dinilai 50%")
