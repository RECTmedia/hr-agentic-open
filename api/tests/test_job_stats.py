"""The job_stats view behind Home: counted in the database, so Home never hits the 1000-row API limit."""
import psycopg
import pytest

from app.config import settings
from tests.conftest import _open_job

INSERT = "insert into applications (job_id, stage, cv_path, cv_filename, cv_mime) values (%s, %s, 'p', 'f.pdf', 'application/pdf')"


async def test_job_stats_counts_each_job_past_1000_rows(db_pool):
    job, other = await _open_job(), await _open_job()
    with psycopg.connect(settings.database_url, autocommit=True) as c:
        for stage in ("needs_review", "screening", "shortlisted", "rejected"):
            c.cursor().executemany(INSERT, [(job, stage)] * 300)
        c.execute(INSERT, (other, "shortlisted"))
        rows = {str(r[0]): r[1:] for r in c.execute("select job_id, review, interview, last_activity is not null from job_stats")}
    assert rows[job] == (600, 300, True)
    assert rows[other] == (0, 1, True)


async def test_job_stats_follows_applications_rls(db_pool):
    job = await _open_job()
    with psycopg.connect(settings.database_url, autocommit=True) as c:
        c.execute(INSERT, (job, "needs_review"))
        c.execute("set role anon")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from job_stats")
        # security_invoker: a signed-in user with no staff profile sees no counts.
        c.execute("reset role")
        c.execute("set role authenticated")
        c.execute("select set_config('request.jwt.claims', '{\"sub\": \"00000000-0000-0000-0000-000000000000\"}', false)")
        assert c.execute("select count(*) from job_stats").fetchone()[0] == 0
