import types
import uuid
from dataclasses import dataclass

import httpx
import psycopg
import pytest
from supabase_auth.errors import AuthApiError, AuthRetryableError

from app import auth
from app.config import settings
from app.main import app, lifespan
from app.pipeline import runner


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json() == {"ok": True}


async def test_write_endpoint_requires_token(client):
    r = await client.post("/jobs", json={"title": "x", "kualifikasi": "x", "persona": "x"})
    assert r.status_code == 401


async def test_ceo_cannot_write(client, ceo_user, as_user):
    as_user(ceo_user)
    r = await client.post("/jobs", json={"title": "x", "kualifikasi": "x", "persona": "x"})
    assert r.status_code == 403


HEADERS = {"Authorization": "Bearer abc"}


async def test_invalid_token_is_401(client):
    r = await client.post("/jobs", headers={"Authorization": "Bearer junk"})
    assert r.status_code == 401


@pytest.mark.parametrize(
    "exc",
    [
        AuthRetryableError("down", 0),
        AuthApiError("boom", 500, "unexpected_failure"),
        httpx.ConnectError("refused"),
        RuntimeError("bad config"),
    ],
)
async def test_auth_outage_is_503_not_401(client, monkeypatch, exc):
    def boom(_token):
        raise exc

    monkeypatch.setattr(auth, "supabase", lambda: types.SimpleNamespace(auth=types.SimpleNamespace(get_user=boom)))
    r = await client.post("/jobs", headers=HEADERS)
    assert r.status_code == 503


async def test_current_user_reads_profile_through_the_pool(client):
    # Real token + real profiles lookup: proves db.pool is open inside the client fixture.
    sb, pw = auth.supabase(), uuid.uuid4().hex
    u = sb.auth.admin.create_user({"email": f"p{uuid.uuid4().hex[:8]}@test.local", "password": pw, "email_confirm": True}).user
    try:
        token = sb.auth.sign_in_with_password({"email": u.email, "password": pw}).session.access_token
        h = {"Authorization": f"Bearer {token}"}
        assert (await client.post("/jobs", headers=h)).status_code == 403  # no profile
        with psycopg.connect(settings.database_url, autocommit=True) as conn:
            conn.execute("insert into profiles (id, role) values (%s, 'hr')", (u.id,))
        assert (await client.post("/jobs", headers=h)).status_code == 422  # hr passes auth, reaches body validation (no body sent)
    finally:
        sb.auth.admin.delete_user(u.id)


@dataclass
class Planted:  # stands in for any callable a crafted checkpoint blob would ask the serializer to import
    x: int = 1


async def test_startup_closes_checkpoints_to_the_anon_key():
    async with lifespan(app):
        serde = runner._graph.checkpointer.serde
        assert not isinstance(serde.loads_typed(serde.dumps_typed(Planted())), Planted)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        rows = conn.execute(
            "select c.relname, c.relrowsecurity, has_table_privilege('anon', c.oid, 'select'), "
            "has_table_privilege('authenticated', c.oid, 'select') from pg_class c "
            "join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relkind in ('r', 'p')"
        ).fetchall()
    names = {r[0] for r in rows}
    assert {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"} <= names
    assert [r[0] for r in rows if not r[1]] == []  # every public table has RLS on
    assert [r[0] for r in rows if r[0].startswith("checkpoint") and (r[2] or r[3])] == []
