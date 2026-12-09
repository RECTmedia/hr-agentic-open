"""Phase 2 schema: new stages, interview/reminder/event tables and the split job_stats counts."""
import psycopg
import pytest

from app.config import settings
from tests.conftest import _open_job

INSERT_APP = (
    "insert into applications (job_id, stage, cv_path, cv_filename, cv_mime) "
    "values (%s, %s, 'p', 'f.pdf', 'application/pdf') returning id"
)
INSERT_INTERVIEW = "insert into interviews (application_id, calcom_uid, start_at, status) values (%s, %s, %s, %s)"


def _conn():
    return psycopg.connect(settings.database_url, autocommit=True)


async def test_new_stages_are_accepted(db_pool):
    job = await _open_job()
    with _conn() as c:
        app_id = c.execute(INSERT_APP, (job, "shortlisted")).fetchone()[0]
        for stage in ("interview_invited", "interview_booked", "offer"):
            c.execute("update applications set stage = %s where id = %s", (stage, app_id))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("update applications set stage = 'bogus' where id = %s", (app_id,))


async def test_interview_uid_is_unique(db_pool):
    job = await _open_job()
    with _conn() as c:
        app_id = c.execute(INSERT_APP, (job, "interview_booked")).fetchone()[0]
        c.execute(INSERT_INTERVIEW, (app_id, "uid-1", "2030-01-01T10:00Z", "booked"))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute(INSERT_INTERVIEW, (app_id, "uid-1", "2030-01-02T10:00Z", "booked"))


async def test_one_reminder_per_application_stage(db_pool):
    job = await _open_job()
    with _conn() as c:
        app_id = c.execute(INSERT_APP, (job, "interview_invited")).fetchone()[0]
        c.execute("insert into reminders (application_id, stage) values (%s, 'interview_invited')", (app_id,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute("insert into reminders (application_id, stage) values (%s, 'interview_invited')", (app_id,))


async def test_job_stats_splits_interview_and_ceo_decision(db_pool):
    job = await _open_job()
    with _conn() as c:
        for stage in ("needs_review", "interview_invited", "offer"):
            c.execute(INSERT_APP, (job, stage))
        for uid, start, status in [
            ("tomorrow", "now() + interval '1 day'", "booked"),
            ("yesterday", "now() - interval '1 day'", "booked"),
            ("cancelled", "now() - interval '1 day'", "cancelled"),
        ]:
            app_id = c.execute(INSERT_APP, (job, "interview_booked")).fetchone()[0]
            c.execute(f"insert into interviews (application_id, calcom_uid, start_at, status) values (%s, %s, {start}, %s)", (app_id, uid, status))
        # Only the latest interview counts: an old past one followed by a rebooked future one is still "interview".
        app_id = c.execute(INSERT_APP, (job, "interview_booked")).fetchone()[0]
        c.execute("insert into interviews (application_id, calcom_uid, start_at, created_at) values (%s, 'old', now() - interval '3 day', now() - interval '5 day')", (app_id,))
        c.execute("insert into interviews (application_id, calcom_uid, start_at) values (%s, 'rebooked', now() + interval '2 day')", (app_id,))
        row = c.execute("select review, interview, ceo_decision, offer from job_stats where job_id = %s", (job,)).fetchone()
    assert row == (1, 4, 1, 1)  # cancelled and rebooked-in-future count as interview


@pytest.mark.parametrize("table", ["interviews", "reminders", "calcom_events"])
def test_new_tables_are_closed_to_anon(table):
    with _conn() as c:
        c.execute("set role anon")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(f"select * from {table}")
