import json

from psycopg.types.json import Jsonb

from app import db
from app.ai.schemas import Checklist, ChecklistItem
from app.reports import data
from tests.conftest import _open_job


async def _apply(job_id: str, name: str, stage: str = "needs_review", **cols) -> str:
    app_id = await db.create_application(job_id, f"{job_id}/{name}.pdf", f"{name}.pdf", "application/pdf")
    cols = {"stage": stage, **cols}
    sets = ", ".join(f"{c} = %s" for c in cols)
    async with db.pool.connection() as conn:
        await conn.execute(f"update applications set {sets} where id = %s", (*cols.values(), app_id))
    return app_id


async def _event(app_id: str, to_stage: str, days: float) -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into stage_events (application_id, from_stage, to_stage, at) "
            "values (%s, null, %s, now() - %s * interval '1 day')", (app_id, to_stage, days)
        )


async def _interview(app_id: str, start_ago_hours: float, end_ago_hours: float | None, status: str = "booked") -> None:
    async with db.pool.connection() as conn:
        await conn.execute(
            "insert into interviews (application_id, calcom_uid, start_at, end_at, status) values "
            "(%s, %s, now() - %s * interval '1 hour', now() - %s * interval '1 hour', %s)",
            (app_id, f"uid-{app_id}", start_ago_hours, end_ago_hours, status),
        )


async def test_attention_counts_and_stuck_lists(db_pool):
    job_id = await _open_job()
    other = await _open_job()  # a second open job with nothing stuck
    old = await _apply(job_id, "old")
    fresh = await _apply(job_id, "fresh")
    invited = await _apply(job_id, "invited", "interview_invited")
    booked = await _apply(job_id, "booked", "interview_booked")
    pending = await _apply(job_id, "pending", "rejected_pending")
    await _event(old, "needs_review", 3.5)
    await _event(fresh, "needs_review", 0.5)
    await _event(invited, "interview_invited", 3)
    await _event(pending, "rejected_pending", 0)
    await _interview(booked, 49, 48)  # ended 2 days ago

    out = await data.attention()
    assert out["generated_at"]
    jobs = {j["job_id"]: j for j in out["jobs"]}
    assert set(jobs) == {job_id, other}
    j = jobs[job_id]
    assert j["title"] == "Finance Manager"
    assert j["counts"] == {"needs_review": 2, "interview_invited": 1, "interview_booked": 1, "rejected_pending": 1}
    assert j["stuck"]["review"] == [{"application_id": old, "name": "old.pdf", "days": 3}]
    assert j["stuck"]["not_booked"] == [{"application_id": invited, "name": "invited.pdf", "days": 3}]
    assert j["stuck"]["decision"] == [{"application_id": booked, "name": "booked.pdf", "days": 2}]
    assert [s["application_id"] for s in j["stuck"]["to_notify"]] == [pending]
    assert jobs[other]["stuck"] == {"review": [], "not_booked": [], "decision": [], "to_notify": []}


async def test_decision_waiting_uses_latest_booked_interview(db_pool):
    job_id = await _open_job()
    cancelled = await _apply(job_id, "cancelled", "interview_booked")
    await _interview(cancelled, 49, 48, status="cancelled")
    soon = await _apply(job_id, "soon", "interview_booked")
    await _interview(soon, 3, None)  # no end_at: start + 1 h, ended 2 h ago, under a day
    long_ago = await _apply(job_id, "longago", "interview_booked")
    await _interview(long_ago, 74, None)  # ended 73 h ago
    [job] = (await data.attention())["jobs"]
    assert job["stuck"]["decision"] == [{"application_id": long_ago, "name": "longago.pdf", "days": 3}]


async def test_attention_with_no_open_jobs(db_pool):
    out = await data.attention()
    assert out["jobs"] == []
    job_id = await _open_job()
    async with db.pool.connection() as conn:
        await conn.execute("update jobs set status = 'closed' where id = %s", (job_id,))
    assert (await data.attention())["jobs"] == []


async def test_finalists_rank_and_cap_at_five(db_pool):
    job_id = await _open_job()
    ids = {
        "short_hi": await _apply(job_id, "short_hi", "shortlisted", skills_score=95),
        "short_lo": await _apply(job_id, "short_lo", "shortlisted", skills_score=60),
        "invited": await _apply(job_id, "invited", "interview_invited", skills_score=50),
        "booked": await _apply(job_id, "booked", "interview_booked", skills_score=40),
        "offer": await _apply(job_id, "offer", "offer", skills_score=30),
        "offer2": await _apply(job_id, "offer2", "offer", skills_score=70),
        "review": await _apply(job_id, "review", "needs_review", skills_score=99),
    }
    out = await data.finalists(job_id)
    assert out["job_id"] == job_id and out["title"] == "Finance Manager" and out["generated_at"]
    assert [f["application_id"] for f in out["finalists"]] == [
        ids["offer2"], ids["offer"], ids["booked"], ids["invited"], ids["short_hi"]
    ]


async def test_finalists_have_no_cv_text_or_phone(db_pool):
    job_id = await _open_job()
    screen = {
        "contact": {"name": "Ani", "email": "a@example.com", "phone": "0812"},
        "results": [{"item_id": "m1", "status": "partly", "evidence": "Menguasai Excel"}],
        "gaps": ["Belum audit"],
        "profile": {"skills": ["Excel"], "years_experience": 5, "roles": ["Accountant"]},
    }
    app_id = await _apply(
        job_id, "ani", "offer", screen=Jsonb(screen), skills_score=80, experience_score=70,
        brief=Jsonb({"summary": "Ringkasan", "gaps": [], "questions": []}),
    )
    await _interview(app_id, -48, None)
    [f] = (await data.finalists(job_id))["finalists"]
    assert f["name"] == "Ani" and f["stage"] == "offer" and f["skills_score"] == 80 and f["experience_score"] == 70
    assert (f["must_met"], f["must_total"], f["nice_met"], f["nice_total"]) == (0, 1, 0, 0)
    assert f["gaps"] == ["Belum audit"] and f["brief_summary"] == "Ringkasan"
    assert f["evidence"] == [{"item": "Menguasai Excel", "status": "partly", "quote": "Menguasai Excel"}]
    assert f["interview"]["status"] == "booked" and f["interview"]["notes"] is None
    text = json.dumps(await data.finalists(job_id))
    assert "phone" not in text and "profile" not in text and "0812" not in text


async def test_finalist_without_screen_or_interview(db_pool):
    job_id = await _open_job()
    await _apply(job_id, "bare", "shortlisted")
    [f] = (await data.finalists(job_id))["finalists"]
    assert f["interview"] is None and f["brief_summary"] is None and f["evidence"] == [] and f["gaps"] == []


async def test_unknown_job_is_none(db_pool):
    assert await data.finalists("00000000-0000-0000-0000-000000000000") is None
    assert await data.finalists("nope") is None


async def _screened_job(met_m1: int, screened: int) -> str:
    job_id = await _open_job()
    checklist = Checklist(
        items=[ChecklistItem(id="m1", kind="must", text="Menguasai Excel"), ChecklistItem(id="n1", kind="nice", text="SAP")],
        excluded=[],
    )
    await db.update_checklist(job_id, checklist)
    for n in range(screened):
        status = "met" if n < met_m1 else "not_met"
        screen = {"results": [{"item_id": "m1", "status": status, "evidence": None}, {"item_id": "n1", "status": "met", "evidence": "x"}]}
        await _apply(job_id, f"c{n}", screen=Jsonb(screen))
    await _apply(job_id, "unscreened", "screening")
    return job_id


async def test_pass_rates_and_note(db_pool):
    job_id = await _screened_job(4, 27)
    rates = await data.pass_rates(job_id)
    assert rates == {"screened": 27, "items": [
        {"id": "m1", "text": "Menguasai Excel", "kind": "must", "met": 4, "pct": 14},  # 14.8% floors: never up to the 15% it warns about
        {"id": "n1", "text": "SAP", "kind": "nice", "met": 27, "pct": 100},
    ]}
    assert data.jd_note_lines(rates) == [
        'Sedikit CV yang memenuhi "Menguasai Excel": 4 dari 27 yang dinilai (14%). Kalau tidak mutlak, pertimbangkan menjadikannya nilai tambah.'
    ]


async def test_pass_rates_below_20_screened_show_no_note(db_pool):
    rates = await data.pass_rates(await _screened_job(1, 19))
    assert rates["screened"] == 19 and rates["items"][0]["pct"] == 5
    assert data.jd_note_lines(rates) == []


async def test_pass_rates_with_nothing_screened(db_pool):
    job_id = await _screened_job(0, 0)  # checklist items, one application still in screening with no screen
    rates = await data.pass_rates(job_id)
    assert rates["screened"] == 0 and [i["pct"] for i in rates["items"]] == [0, 0] and [i["met"] for i in rates["items"]] == [0, 0]
    assert data.jd_note_lines(rates) == []


def test_jd_note_threshold_lowest_first_and_cap():
    def item(i, met):
        return {"id": f"m{i}", "text": f"T{i}", "kind": "must", "met": met, "pct": met * 100 // 20}
    rates = {"screened": 20, "items": [item(1, 3), item(2, 2), item(3, 0), item(4, 1), item(5, 4)]}
    lines = data.jd_note_lines(rates)
    assert [l.split('"')[1] for l in lines] == ["T3", "T4", "T2"]  # 3 of 20 is exactly 15%: no note
    assert data.jd_note_lines({"screened": 20, "items": [{**item(1, 0), "kind": "nice"}]}) == []


async def test_ties_are_ordered_the_same_every_time(db_pool):
    job_id = await _open_job()
    # same stage and score; same days, so the name decides, then the id
    f = [await _apply(job_id, n, "shortlisted", skills_score=80) for n in ("c", "a", "b")]
    s = [await _apply(job_id, n, "needs_review") for n in ("zed", "amy", "amy")]
    for i in s:
        await _event(i, "needs_review", 3.5)
    assert [x["application_id"] for x in (await data.finalists(job_id))["finalists"]] == sorted(f)
    job = next(j for j in (await data.attention())["jobs"] if j["job_id"] == job_id)
    assert [x["application_id"] for x in job["stuck"]["review"]] == [*sorted(s[1:]), s[0]]
