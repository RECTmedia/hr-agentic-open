"""The Tim Agent page reads counts per agent from the database, and each agent's own steps."""
from datetime import datetime, timedelta

from app import db
from app.agent import daily
from app.reports.render import WIB
from tests.conftest import _open_job


async def _confirming(job_id: str, name: str, sent=True, responded=False, wants_hr=False) -> str:
    async with db.pool.connection() as conn:
        cid = (await (await conn.execute("insert into candidates (name) values (%s) returning id", (name,))).fetchone())["id"]
        aid = (await (await conn.execute(
            "insert into applications (job_id, candidate_id, cv_path, cv_filename, cv_mime, stage) "
            "values (%s, %s, 'x/a.pdf', 'a.pdf', 'application/pdf', 'confirming') returning id", (job_id, cid))).fetchone())["id"]
        await conn.execute(
            "insert into confirmations (application_id, token_hash, sent_at, send_after, expires_at, responded_at, wants_hr) "
            "values (%s, %s, %s, %s, now() + interval '7 days', %s, %s)",
            (aid, f"h-{aid}", datetime.now(WIB) if sent else None, None if sent else datetime.now(WIB) + timedelta(hours=8),
             datetime.now(WIB) if responded else None, wants_hr))
    return str(aid)


async def test_counts_per_agent_and_the_run(client, as_user, hr_user):
    job = await _open_job()
    await _confirming(job, "Ani")
    await _confirming(job, "Budi", responded=True, wants_hr=True)
    await _confirming(job, "Cici", sent=False)
    async with db.pool.connection() as conn:
        await conn.execute("insert into agent_runs (run_date, status, finished_at) values (%s, 'done', now())", (daily.wib_today(),))
    as_user(hr_user)
    s = (await client.get("/agents/status")).json()
    assert s["hr"]["run"]["status"] == "done" and s["hr"]["scheduled"] in (True, False)
    k = s["kandidat"]
    assert (k["contacted"], k["answered"], k["to_hr"], k["not_replied"], k["queued"]) == (2, 1, 1, 1, 1)
    assert k["next_reminder"] is not None and s["tools"]["penilai"].endswith("CV dinilai")


async def test_each_agent_lists_only_its_own_steps(client, as_user, hr_user):
    job = await _open_job()
    await _confirming(job, "Ani", responded=True)
    as_user(hr_user)
    kandidat = (await client.get("/agents/kandidat/activity")).json()["steps"]
    assert sorted(s["text"] for s in kandidat) == ["Mencatat jawaban kandidat", "Menghubungi kandidat"]
    assert all(s["candidate"] == "Ani" for s in kandidat)
    hr = (await client.get("/agents/hr/activity")).json()["steps"]
    assert hr == []  # no run and no cards today: the Penilai CV tool's work is never shown as an agent's
    assert (await client.get("/agents/hr/activity?date=kemarin")).status_code == 422
    assert (await client.get("/agents/lain/activity")).status_code == 422
