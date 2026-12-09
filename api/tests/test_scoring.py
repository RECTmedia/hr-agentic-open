"""Job seniority, weights and contact cut-offs; scores saved with the screen and recomputed on a change."""
from psycopg.types.json import Jsonb

from app import db
from app.ai.schemas import Checklist, ChecklistItem
from app.pipeline import runner
from tests.conftest import _open_job, evaluation

MANAGER = {"competency": 35, "experience": 20, "ownership": 15, "leadership": 20, "strategic": 10}


async def _one(sql: str, *args):
    async with db.pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchone()


async def _screened(job_id: str | None = None) -> tuple[str, str]:
    job_id = job_id or await _open_job()
    app_id = await db.create_application(job_id, f"{job_id}/cv.pdf", "cv.pdf", "application/pdf")
    await runner.run_screening(app_id)
    return job_id, app_id


async def test_new_job_takes_checklist_seniority(db_pool):
    c = Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[], seniority="senior")
    job = await db.create_job("Akuntan Senior", "Excel", "Teliti", c, None)
    assert job["seniority"] == "senior" and job["weights"] is None
    assert job["contact_min_score"] == 60 and job["contact_min_coverage"] == 60


async def test_screen_saves_scores(pipeline):
    _, app_id = await _screened()
    row = await _one("select overall_score, weight_coverage, eligibility, potential, skills_score, experience_score, screen "
                     "from applications where id = %s", app_id)
    assert (row["overall_score"], row["weight_coverage"], row["eligibility"], row["potential"]) == (80, 100, "memenuhi", "normal")
    assert (row["skills_score"], row["experience_score"]) == (80, 80)
    assert row["screen"]["qualification_gaps"] == []


async def test_scoring_recomputes(pipeline, client, hr_user, as_user):
    job_id, app_id = await _screened()
    # experience not assessed: manager weights cover 80% of the weight
    ev = evaluation(score=4, experience=None, strategic=2, state="no_information").model_dump()
    async with db.pool.connection() as conn:
        await conn.execute("update applications set screen = jsonb_set(screen, '{evaluation}', %s) where id = %s", (Jsonb(ev), app_id))
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "manager", "weights": None,
                                                         "contact_min_score": 70, "contact_min_coverage": 50})
    assert r.status_code == 200 and r.json()["recomputed"] == 1
    row = await _one("select overall_score, weight_coverage from applications where id = %s", app_id)
    assert row["weight_coverage"] == 80 and row["overall_score"] == round((35 * 80 + 15 * 80 + 20 * 80 + 10 * 40) / 80)
    job = await db.get_job(job_id)
    assert (job["seniority"], job["contact_min_score"], job["contact_min_coverage"]) == ("manager", 70, 50)


async def test_scoring_explicit_weights(pipeline, client, hr_user, as_user):
    job_id, _ = await _screened()
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "mid", "weights": MANAGER})
    assert r.status_code == 200
    assert (await db.get_job(job_id))["weights"] == MANAGER


async def test_scoring_refuses_bad_weights(pipeline, client, hr_user, as_user):
    job_id, app_id = await _screened()
    as_user(hr_user)
    bad = {**MANAGER, "strategic": 0}  # totals 90
    assert (await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "manager", "weights": bad})).status_code == 422
    assert (await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "manager", "contact_min_score": 101})).status_code == 422
    assert (await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "boss"})).status_code == 422
    job = await db.get_job(job_id)
    assert job["seniority"] is None and job["weights"] is None and job["contact_min_score"] == 60


async def test_scoring_unknown_job_404(db_pool, client, hr_user, as_user):
    as_user(hr_user)
    r = await client.put("/jobs/00000000-0000-0000-0000-000000000000/scoring", json={"seniority": "mid"})
    assert r.status_code == 404


async def test_old_screen_not_recomputed(pipeline, client, hr_user, as_user):
    job_id, app_id = await _screened()
    async with db.pool.connection() as conn:  # a legacy screen: no evaluation, no scores
        await conn.execute("update applications set screen = screen - 'evaluation', overall_score = null, "
                           "weight_coverage = null where id = %s", (app_id,))
    as_user(hr_user)
    r = await client.put(f"/jobs/{job_id}/scoring", json={"seniority": "junior"})
    assert r.json()["recomputed"] == 0
    row = await _one("select overall_score, weight_coverage from applications where id = %s", app_id)
    assert row["overall_score"] is None and row["weight_coverage"] is None
