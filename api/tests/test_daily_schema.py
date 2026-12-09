"""Morning-run schema: one agent run and one email per date, and cards that can belong to a run instead of a chat."""
import datetime

import psycopg
import pytest

from app.config import settings

DAY = datetime.date(2026, 12, 6)
INSERT_RUN = "insert into agent_runs (run_date) values (%s)"
INSERT_RUN_CARD = "insert into pending_actions (agent_run_date, kind, summary, payload) values (%s, 'reject', 's', '{}')"


def _conn():
    return psycopg.connect(settings.database_url, autocommit=True)


async def test_one_agent_run_per_date(db_pool):
    with _conn() as c:
        c.execute(INSERT_RUN, (DAY,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute(INSERT_RUN, (DAY,))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("insert into agent_runs (run_date, status) values (%s, 'maybe')", (DAY + datetime.timedelta(days=1),))


async def test_one_daily_email_per_date(db_pool):
    with _conn() as c:
        c.execute("insert into daily_emails (run_date) values (%s)", (DAY,))
        with pytest.raises(psycopg.errors.UniqueViolation):
            c.execute("insert into daily_emails (run_date) values (%s)", (DAY,))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("insert into daily_emails (run_date, status) values (%s, 'maybe')", (DAY + datetime.timedelta(days=1),))


async def test_card_has_exactly_one_owner(db_pool, hr_user):
    with _conn() as c:
        with pytest.raises(psycopg.errors.CheckViolation):  # neither
            c.execute("insert into pending_actions (kind, summary, payload) values ('reject', 's', '{}')")
        c.execute(INSERT_RUN, (DAY,))
        c.execute(INSERT_RUN_CARD, (DAY,))  # run-only card: no session, no creator
        sid = c.execute("insert into chat_sessions (user_id) values (%s) returning id", (hr_user.id,)).fetchone()[0]
        with pytest.raises(psycopg.errors.CheckViolation):  # both
            c.execute(
                "insert into pending_actions (session_id, created_by, agent_run_date, kind, summary, payload) "
                "values (%s, %s, %s, 'reject', 's', '{}')",
                (sid, hr_user.id, DAY),
            )
        c.execute(
            "insert into pending_actions (session_id, created_by, kind, summary, payload) values (%s, %s, 'reject', 's', '{}')",
            (sid, hr_user.id),
        )  # chat-only card


async def test_deleting_a_run_deletes_its_cards(db_pool):
    with _conn() as c:
        c.execute(INSERT_RUN, (DAY,))
        c.execute(INSERT_RUN_CARD, (DAY,))
        c.execute("delete from agent_runs where run_date = %s", (DAY,))
        assert c.execute("select count(*) from pending_actions").fetchone()[0] == 0


@pytest.mark.parametrize("role", ["anon", "authenticated"])
@pytest.mark.parametrize("table", ["agent_runs", "daily_emails"])
def test_new_tables_are_closed_to_anon_and_authenticated(role, table):
    with _conn() as c:
        c.execute(f"set role {role}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(f"select * from {table}")
