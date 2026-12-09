import copy
import json
import re
import time

import httpx
import openai
import pytest

from app import db
from app.ai.schemas import HirePick, PickReason
from app.reports import pick

JOB = "0b5e2c1a-7d3f-4e8a-9c6b-1f2e3d4c5b6a"
ANI = "a0000000-0000-4000-8000-000000000009"  # "9" only in the id: ids are not data
BUDI = "b0000000-0000-4000-8000-00000000000b"


def _report(notes="Tenang, contoh rekonsiliasi jelas."):
    return {
        "job_id": JOB, "title": "Finance Manager", "generated_at": "2026-12-03T01:02:03+00:00",
        "finalists": [
            {
                "application_id": ANI, "name": "Ani Lestari", "stage": "interview_booked",
                "skills_score": 82, "experience_score": 70, "must_met": 4, "must_total": 4, "nice_met": 1, "nice_total": 3,
                "gaps": ["Belum ada pengalaman audit"],
                "interview": {"start_at": "2026-12-05T07:30:00+00:00", "status": "booked", "notes": notes},
                "brief_summary": "7 tahun di akuntansi, memimpin tutup buku bulanan.",
                "evidence": [{"item": "Menguasai Excel", "status": "met", "quote": "Excel lanjutan (pivot, VLOOKUP)"}],
            },
            {
                "application_id": BUDI, "name": "Muslim Supriadi", "stage": "shortlisted",
                "skills_score": 64, "experience_score": 55, "must_met": 3, "must_total": 4, "nice_met": 0, "nice_total": 3,
                "gaps": [], "interview": None, "brief_summary": None,
                "evidence": [{"item": "Menguasai Excel", "status": "partly", "quote": "Excel dasar"}],
            },
        ],
    }


GOOD = PickReason(text="Ani led the monthly close.", evidence="memimpin tutup buku bulanan")


def _pick(app_id=ANI, reasons=(GOOD,), risks=()):
    return HirePick(application_id=app_id, reasons=list(reasons), risks=list(risks))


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
def stub(monkeypatch, db_pool):
    monkeypatch.setattr(pick, "_cache", {})

    def install(*answers):
        s = Stub(*answers)
        monkeypatch.setattr(pick, "_picker", lambda: s)
        return s

    return install


async def _runs():
    async with db.pool.connection() as conn:
        cur = await conn.execute("select ok, job_id::text as job_id, output, error from ai_runs where step = 'finalist_pick' order by id")
        return await cur.fetchall()


async def test_valid_pick_is_returned_with_name(stub):
    s = stub(_pick(risks=["No audit experience yet."]))
    outcome = await pick.make_pick(_report())
    assert outcome == (
        {
            "application_id": ANI, "name": "Ani Lestari",
            "reasons": [{"text": "Ani led the monthly close.", "evidence": "memimpin tutup buku bulanan"}],
            "risks": ["No audit experience yet."],
        },
        None,
    )
    assert json.loads(s.messages[1][1]) == _report()["finalists"]  # the finalists JSON only
    [run] = await _runs()
    assert run["ok"] is True and run["job_id"] == JOB and run["output"] == outcome.pick


async def test_pick_outside_finalists_is_rejected(stub):
    s = stub(_pick(app_id="someone-else"), _pick(app_id="someone-else"))
    assert await pick.make_pick(_report()) == (None, "failed_checks")
    assert s.calls == 2
    assert [(r["ok"], r["job_id"]) for r in await _runs()] == [(False, JOB), (False, JOB)]


@pytest.mark.parametrize("invented", [
    _pick(reasons=[PickReason(text="Ani has 10 years in accounting.", evidence="7 tahun di akuntansi")]),
    _pick(reasons=[PickReason(text="Ani has 9 years in accounting.", evidence="7 tahun di akuntansi")]),
    _pick(risks=["Only 2.5 years as a manager."]),
    _pick(risks=["Handled 5,000 invoices a month."]),  # a grouping, not 5 and 0
    _pick(reasons=[PickReason(text="Ani managed a Rp 4.000.000.000 budget.", evidence="memimpin tutup buku bulanan")]),
    _pick(reasons=[PickReason(text="Ani has ten years in accounting.", evidence="7 tahun di akuntansi")]),  # the data says 7
])
async def test_invented_number_is_rejected(stub, invented):
    s = stub(invented, _pick())
    outcome = await pick.make_pick(_report())
    assert outcome.error is None and outcome.pick["reasons"] == [GOOD.model_dump()] and s.calls == 2


@pytest.mark.parametrize("text", [
    "Budget Rp 7.000.000,00 a month.",  # 7 and 0 are in the data; the amount is not
    "Handled 4,000,000.50 in payables.",
    "Managed a Rp 4 billion budget.",  # 4 is in the data; the scale word is the problem
    "Gaji 7 juta.",
    "Gaji 4 miliar.",
    "Saved 7 million a month.",
    "Saved 4 trillion.",
    "Saved 7k a month.",
    "Saved 4K a month.",
    "Gaji 7rb per bulan.",
    "Gaji Rp5juta.",  # no space after the digit
    "Gaji 5juta.",
    "Saved 5million a month.",
    "Gaji 4miliar.",
])
async def test_money_and_scale_words_are_rejected(stub, text):
    s = stub(_pick(risks=[text]), _pick())
    outcome = await pick.make_pick(_report())
    assert outcome.error is None and outcome.pick["risks"] == [] and s.calls == 2


@pytest.mark.parametrize("text", ["Gaji sejuta.", "Gajinya jutaan rupiah.", "5 kali", "5 kg", "5 km", "Si rubah cerdik.", "Rubah 5 ekor."])
def test_scale_words_do_not_match_inside_other_words(text):
    assert not pick._NUMBER_WORD.search(text)


def test_grouped_decimal_is_one_number():
    assert pick._numbers("Rp 7.000.000,00") == {7000000.0}
    assert pick._numbers("4,000,000.50") == {4000000.5}
    assert pick._numbers("1.000,5 and 2,500.5") == {1000.5, 2500.5}
    assert pick._numbers("1,5 12,5 2.500 1,000") == {1.5, 12.5, 2500.0, 1000.0}


async def test_numbers_compare_by_value_with_date_parts_and_finalist_count(stub):
    text = "Interviewed 5 Dec 2026, 7.0 years, best of the 2 finalists, skills 82."
    stub(_pick(reasons=[PickReason(text=text, evidence="7 tahun di akuntansi")]))
    outcome = await pick.make_pick(_report())
    assert outcome.error is None and outcome.pick["reasons"][0]["text"] == text


def test_digit_groupings_are_one_number():
    assert pick._numbers("2.500 and 2,500, 1,5 or 1.5, Rp 4.000.000.000, 7.0") == {2500.0, 1.5, 4e9, 7.0}


async def test_grouped_number_in_the_data_passes(stub):
    report = _report(notes="Mengelola 1.250 faktur per bulan.")
    reason = PickReason(text="Ani handles 1,250 invoices a month.", evidence="Mengelola 1.250 faktur per bulan")
    stub(_pick(reasons=[reason]))
    assert (await pick.make_pick(report)).pick["reasons"] == [reason.model_dump()]


async def test_retry_says_why_the_answer_was_rejected(stub):
    s = stub(_pick(risks=["Handled 5,000 invoices a month."]), _pick())
    assert (await pick.make_pick(_report())).pick and s.calls == 2
    assert s.messages[:2] == [("system", pick.SYSTEM_PROMPT), ("human", json.dumps(_report()["finalists"], ensure_ascii=False))]
    assert s.messages[2:] == [("human", "Your previous answer was rejected: a number is not in the data.")]


async def test_reason_without_real_evidence_is_dropped(stub):
    fake = PickReason(text="Ani audited a listed company.", evidence="pengalaman audit di Big Four")
    other = PickReason(text="Budi's Excel.", evidence="Excel dasar")  # real, but Budi's evidence, not Ani's
    blank = PickReason(text="Steady.", evidence=" ")
    stub(_pick(reasons=[fake, GOOD, other, blank]))
    assert (await pick.make_pick(_report())).pick["reasons"] == [GOOD.model_dump()]


@pytest.mark.parametrize("evidence", ["a", ", ", "memimpin", "7 tahun"])
async def test_too_short_evidence_is_dropped(stub, evidence):
    # real substrings of the data, but one word, or under 10 characters: not evidence
    short = PickReason(text="Ani is steady.", evidence=evidence)
    stub(_pick(reasons=[short, GOOD]))
    assert (await pick.make_pick(_report())).pick["reasons"] == [GOOD.model_dump()]


async def test_interview_time_digits_are_not_data(stub):
    # the interview is at 2026-12-05T07:30:00+00:00: "30" is a clock minute, not a fact
    s = stub(_pick(reasons=[PickReason(text="Ani has 30 years in accounting.", evidence="7 tahun di akuntansi")]), _pick())
    outcome = await pick.make_pick(_report())
    assert outcome.pick["reasons"] == [GOOD.model_dump()] and s.calls == 2


async def test_no_reason_left_is_no_pick(stub):
    fake = PickReason(text="Ani audited a listed company.", evidence="pengalaman audit di Big Four")
    s = stub(_pick(reasons=[fake]), _pick(reasons=[fake]))
    assert await pick.make_pick(_report()) == (None, "failed_checks") and s.calls == 2


async def test_unfair_reason_and_risk_are_dropped(stub):
    unfair = PickReason(text="As a young female hire she will adapt fast.", evidence="memimpin tutup buku bulanan")
    stub(_pick(reasons=[unfair, GOOD], risks=["Ani masih lajang.", "No audit experience yet."]))
    outcome = await pick.make_pick(_report())
    assert outcome.pick["reasons"] == [GOOD.model_dump()] and outcome.pick["risks"] == ["No audit experience yet."]


@pytest.mark.parametrize("risk", ["5 months pregnant; leave likely soon", "Punya 2 anak kecil", "Plans to start a family.", "No photo on the CV."])
async def test_family_and_photo_risks_are_dropped(stub, risk):
    stub(_pick(risks=[risk, "No audit experience yet."]))
    assert (await pick.make_pick(_report())).pick["risks"] == ["No audit experience yet."]


async def test_family_reason_is_dropped(stub):
    family = PickReason(text="Ani has 2 children, so she is settled.", evidence="memimpin tutup buku bulanan")
    stub(_pick(reasons=[family, GOOD]))
    assert (await pick.make_pick(_report())).pick["reasons"] == [GOOD.model_dump()]


async def test_unfair_note_sentences_never_reach_the_model(stub):
    report = _report(notes="Tenang. Sedang hamil 5 bulan. Masih lajang.\nContoh rekonsiliasi jelas.")
    s = stub(_pick())
    await pick.make_pick(report)
    [ani, _] = json.loads(s.messages[1][1])
    assert ani["interview"]["notes"] == "Tenang. Contoh rekonsiliasi jelas."
    assert "hamil" not in s.messages[1][1] and "lajang" not in s.messages[1][1]
    assert report["finalists"][0]["interview"]["notes"].startswith("Tenang. Sedang hamil")  # the files print HR's notes as written


async def test_finalist_names_do_not_trip_the_filter(stub):
    # "Muslim" alone is a religion word; as a finalist's name it is not about religion.
    reason = PickReason(text="Stronger Excel than Muslim Supriadi.", evidence="Excel lanjutan (pivot, VLOOKUP)")
    stub(_pick(reasons=[reason], risks=["Muslim Supriadi is close behind."]))
    outcome = await pick.make_pick(_report())
    assert outcome.pick["reasons"] == [reason.model_dump()] and outcome.pick["risks"] == ["Muslim Supriadi is close behind."]


async def test_transport_error_is_unreadable(stub):
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://x"))
    s = stub(err, err)
    assert await pick.make_pick(_report()) == (None, "unreadable")
    assert s.calls == 2 and [r["ok"] for r in await _runs()] == [False, False]


async def test_client_construction_error_is_unreadable(stub, monkeypatch):
    def boom():
        raise openai.OpenAIError("Missing credentials")

    monkeypatch.setattr(pick, "_picker", boom)
    assert await pick.make_pick(_report()) == (None, "unreadable")


async def test_validation_error_retries_once_then_fails(stub, caplog):
    too_many_risks = {"application_id": ANI, "reasons": [GOOD.model_dump()], "risks": ["Ani masih lajang"] * 4}
    s = stub(too_many_risks, {"nope": 1})
    assert await pick.make_pick(_report()) == (None, "failed_checks") and s.calls == 2
    assert "lajang" not in caplog.text


async def test_same_data_is_cached(stub):
    s = stub(_pick(), _pick())
    first = await pick.make_pick(_report())
    assert await pick.make_pick(copy.deepcopy(_report())) == first and s.calls == 1
    await pick.make_pick(_report(notes="Changed notes."))
    assert s.calls == 2 and len(await _runs()) == 2


async def test_failed_pick_is_reused_for_five_minutes(stub):
    err = openai.APIConnectionError(request=httpx.Request("POST", "https://x"))
    s = stub(err, err, _pick())
    assert await pick.make_pick(_report()) == (None, "unreadable")
    assert await pick.make_pick(_report()) == (None, "unreadable") and s.calls == 2
    [(key, (outcome, expires))] = pick._cache.items()
    assert pick.FAILED_TTL == 300 and 299 < expires - time.monotonic() <= 300
    pick._cache[key] = (outcome, time.monotonic() - 1)  # five minutes later
    assert (await pick.make_pick(_report())).pick["name"] == "Ani Lestari" and s.calls == 3
    assert (await pick.make_pick(_report())).pick and s.calls == 3  # the success replaced the entry


async def test_fewer_than_two_finalists_skips_the_ai(stub):
    s = stub()
    report = _report()
    report["finalists"] = report["finalists"][:1]
    assert await pick.make_pick(report) == (None, "not_enough") and s.calls == 0
    assert await _runs() == []


def test_prompt_forbids_protected_topics():
    for word in ("gender", "religion", "marital status", "appearance", "family plans", "photo"):
        assert word in pick.SYSTEM_PROMPT
    assert re.search(r"\bage\b", pick.SYSTEM_PROMPT)
    for rule in ("numbers only from the data", "write every number in digits", "quote evidence exactly", "write in english"):
        assert rule in pick.SYSTEM_PROMPT.lower()


async def test_audit_write_failure_does_not_break_the_pick(stub, monkeypatch, caplog):
    stub(_pick())

    async def boom(*a, **k):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(db, "record_ai_run", boom)
    outcome = await pick.make_pick(_report())
    assert outcome.pick["name"] == "Ani Lestari" and outcome.error is None
    assert "RuntimeError" in caplog.text and "secret detail" not in caplog.text
