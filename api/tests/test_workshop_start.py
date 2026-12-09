"""Startup seeding: container startup creates one HR login on its first start, and never a second."""
import uuid

import psycopg

from app.config import settings
from scripts import workshop_start


def test_the_hr_login_is_made_once_and_supabase_is_seen_ready():
    made: list[str] = []

    def create_user(email: str, password: str) -> str:
        uid = str(uuid.uuid4())
        with psycopg.connect(settings.database_url, autocommit=True) as conn:
            conn.execute("insert into auth.users (id, email) values (%s, %s)", (uid, email))
        made.append(uid)
        return uid

    try:
        with psycopg.connect(settings.database_url, autocommit=True) as conn:
            conn.execute("delete from public.profiles where role = 'hr'")
        assert workshop_start.seed_hr(create_user, "hr@workshop.local", "x") is True
        assert workshop_start.seed_hr(create_user, "hr@workshop.local", "x") is False  # second start: nothing new
        assert len(made) == 1
        with psycopg.connect(settings.database_url) as conn:
            assert conn.execute("select role from public.profiles where id = %s", (made[0],)).fetchone()[0] == "hr"
        import time
        workshop_start.wait_for_supabase(time.monotonic() + 5)  # local Supabase has auth and storage: returns at once
    finally:
        with psycopg.connect(settings.database_url, autocommit=True) as conn:
            for uid in made:
                conn.execute("delete from auth.users where id = %s", (uid,))
