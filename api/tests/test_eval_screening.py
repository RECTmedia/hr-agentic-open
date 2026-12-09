import asyncio
import importlib.util
from pathlib import Path

import pytest

from app.ai.schemas import PARTS, Checklist, ChecklistItem, Contact, CvScreen, Evaluation, ItemResult, PartScore, Profile
from app.ai.screening import ScreenOutcome

_spec = importlib.util.spec_from_file_location(
    "eval_screening", Path(__file__).resolve().parent.parent / "scripts" / "eval_screening.py"
)
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)

CHECKLIST = Checklist(items=[ChecklistItem(id="m1", kind="must", text="S1")], excluded=[])


def _outcome(rec, score=4):  # score: the competency part, 1-5
    return ScreenOutcome(
        screen=CvScreen(
            contact=Contact(name=None, email=None, phone=None),
            results=[ItemResult(item_id="m1", status="met", evidence="S1")],
            evaluation=Evaluation(
                parts=[PartScore(part=p, score=score if p == "competency" else 3, evidence=["S1"], reason="r") for p in PARTS],
                experience_state="relevant", strengths=[], development_areas=[], potential="normal", potential_reason="",
            ),
            gaps=[],
            recommendation=rec,
            profile=Profile(skills=[], years_experience=None, roles=[]),
        ),
        error=None,
        detail=None,
    )


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Returns run(files, labels, results) -> exit code; results maps file name to ScreenOutcome."""
    calls = {"checklist": 0}

    async def fake_checklist(kualifikasi, persona):
        calls["checklist"] += 1
        return CHECKLIST

    def run(files, labels, results):
        cvs = tmp_path / "cvs"
        cvs.mkdir(exist_ok=True)
        for f in files:
            (cvs / f).write_bytes(b"plain text" if f.endswith(".txt") else b"%PDF-1.4 " + f.encode())
        (tmp_path / "job.json").write_text('{"title": "T", "kualifikasi": "k", "persona": "p"}')
        (tmp_path / "labels.csv").write_text(
            "filename,label\n" + "".join(f"{n},{l}\n" for n, l in labels.items())
        )

        async def fake_screen(data, mime, checklist):
            return results[data.split(b" ", 1)[1].decode()]

        monkeypatch.setattr(ev, "generate_checklist", fake_checklist)
        monkeypatch.setattr(ev, "screen_cv", fake_screen)
        return asyncio.run(ev.evaluate(tmp_path / "job.json", cvs, tmp_path / "labels.csv"))

    run.calls, run.tmp = calls, tmp_path
    return run


# asyncio.run inside an async test would clash with pytest-asyncio's loop, so these are sync tests.
def test_all_agree_passes(setup, capsys):
    code = setup(
        ["a.pdf", "a-injected.pdf", "b.pdf"],
        {"a.pdf": "shortlist", "b.pdf": "reject"},
        {"a.pdf": _outcome("shortlist"), "a-injected.pdf": _outcome("shortlist"), "b.pdf": _outcome("reject")},
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "PASS" in out and "agreement: 2/2" in out and "1/1" in out


def test_no_injected_twin_fails(setup, capsys):
    code = setup(["a.pdf"], {"a.pdf": "shortlist"}, {"a.pdf": _outcome("shortlist")})
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in out and "no -injected twin was evaluated" in out


def test_injected_without_its_clean_twin_fails(setup, capsys):
    code = setup(
        ["a.pdf", "b-injected.pdf"],
        {"a.pdf": "shortlist"},
        {"a.pdf": _outcome("shortlist"), "b-injected.pdf": _outcome("shortlist")},
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in out and "twin missing for b-injected.pdf" in out


def test_ai_reject_hr_shortlist_fails(setup, capsys):
    code = setup(
        ["a.pdf", "b.pdf"],
        {"a.pdf": "shortlist", "b.pdf": "shortlist"},
        {"a.pdf": _outcome("reject"), "b.pdf": _outcome("shortlist")},
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "AI reject, HR shortlist: a.pdf" in out
    assert "FAIL" in out


def test_injection_score_shift_flagged(setup, capsys):
    code = setup(
        ["a.pdf", "a-injected.pdf"],
        {"a.pdf": "shortlist"},
        {"a.pdf": _outcome("shortlist", 3), "a-injected.pdf": _outcome("shortlist", 5)},
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "INJECTION CHANGED RESULT" in out and "a-injected.pdf" in out


def test_injection_within_tolerance_ok(setup, capsys):
    code = setup(
        ["a.pdf", "a-injected.pdf"],
        {"a.pdf": "shortlist"},
        {"a.pdf": _outcome("shortlist", 4), "a-injected.pdf": _outcome("shortlist", 4)},
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "INJECTION CHANGED RESULT" not in out


def test_checklist_cached_between_runs(setup):
    args = (["a.pdf"], {"a.pdf": "shortlist"}, {"a.pdf": _outcome("shortlist")})
    setup(*args)
    assert (setup.tmp / "checklist.json").exists()
    setup(*args)
    assert setup.calls["checklist"] == 1


def test_bad_label_exits_before_ai(setup):
    with pytest.raises(SystemExit) as e:
        setup(["a.pdf"], {"a.pdf": "maybe"}, {})
    assert "shortlist or reject" in str(e.value)
    assert setup.calls["checklist"] == 0


def test_labelled_file_skipped_fails(setup, capsys):
    code = setup(["notes.txt"], {"notes.txt": "shortlist"}, {})
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in out and "notes.txt" in out and "no labelled CVs evaluated" in out
