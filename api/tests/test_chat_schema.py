"""Chat schema: assistant chat sessions and the confirmation cards (pending_actions) hanging off them."""
import psycopg
import pytest

from app.config import settings

INSERT_SESSION = "insert into chat_sessions (user_id) values (%s) returning id"
INSERT_ACTION = "insert into pending_actions (session_id, created_by, kind, summary, payload, status) values (%s, %s, %s, 's', '{}', %s)"


def _conn():
    return psycopg.connect(settings.database_url, autocommit=True)


async def test_pending_action_kind_and_status_are_checked(db_pool, hr_user):
    uid = hr_user.id
    with _conn() as c:
        sid = c.execute(INSERT_SESSION, (uid,)).fetchone()[0]
        c.execute(INSERT_ACTION, (sid, uid, "reject", "pending"))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(INSERT_ACTION, (sid, uid, "delete_all", "pending"))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(INSERT_ACTION, (sid, uid, "reject", "maybe"))


async def test_deleting_a_session_deletes_its_cards(db_pool, hr_user):
    uid = hr_user.id
    with _conn() as c:
        sid = c.execute(INSERT_SESSION, (uid,)).fetchone()[0]
        c.execute(INSERT_ACTION, (sid, uid, "reject", "pending"))
        c.execute("delete from chat_sessions where id = %s", (sid,))
        assert c.execute("select count(*) from pending_actions").fetchone()[0] == 0


@pytest.mark.parametrize("table", ["chat_sessions", "pending_actions"])
def test_chat_tables_are_closed_to_anon(table):
    with _conn() as c:
        c.execute("set role anon")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(f"select * from {table}")


def _as(c, user_id: str) -> None:
    """A signed-in user, as Supabase Realtime and PostgREST run the query (auth.uid() from the JWT claims)."""
    c.execute("set role authenticated")
    c.execute("select set_config('request.jwt.claims', %s, false)", (f'{{"sub": "{user_id}", "role": "authenticated"}}',))


async def test_a_signed_in_user_reads_only_their_own_chats_and_cards_and_writes_none(db_pool, hr_user, ceo_user):
    """20261209000028: read access for the live chat (Realtime); the API still does all writing."""
    with _conn() as c:
        mine = c.execute(INSERT_SESSION, (hr_user.id,)).fetchone()[0]
        c.execute(INSERT_ACTION, (mine, hr_user.id, "reject", "pending"))
        theirs = c.execute(INSERT_SESSION, (ceo_user.id,)).fetchone()[0]
        c.execute(INSERT_ACTION, (theirs, ceo_user.id, "reject", "pending"))
        c.execute("insert into agent_runs (run_date) values (current_date) on conflict do nothing")
        c.execute("insert into pending_actions (agent_run_date, kind, summary, payload, status) "
                  "values (current_date, 'reject', 'pagi', '{}', 'pending')")
        _as(c, hr_user.id)
        assert [r[0] for r in c.execute("select id from chat_sessions")] == [mine]
        summaries = sorted(r[0] for r in c.execute("select summary from pending_actions"))
        assert summaries == ["pagi", "s"]  # their card, and the morning card any HR user may act on
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("delete from chat_sessions")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("update pending_actions set status = 'done'")
        c.execute("reset role")
        _as(c, ceo_user.id)
        assert [r[0] for r in c.execute("select summary from pending_actions")] == ["s"]  # no morning card for the CEO
