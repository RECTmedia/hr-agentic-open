"""Container startup helper: wait for Supabase's schemas, run migrations, seed the initial HR login, then start the API.
Containers in Compose start together, so startup ordering is handled here automatically."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg  # noqa: E402

from app.config import settings  # noqa: E402
from scripts import migrate  # noqa: E402

WAIT_SECONDS = 180


def wait_for_supabase(deadline: float) -> None:
    """auth.users comes from the auth container and storage.buckets from storage; our migrations need both."""
    last = ""
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
                row = conn.execute("select to_regclass('auth.users'), to_regclass('storage.buckets')").fetchone()
                if row[0] and row[1]:
                    return
                last = "menunggu layanan auth dan storage Supabase"
        except psycopg.OperationalError:
            last = "menunggu database"
        print(last, flush=True)
        time.sleep(3)
    sys.exit(f"Supabase belum siap setelah {WAIT_SECONDS} detik ({last}). Cek: podman pod logs hr-workshop")


def seed_hr(create_user, email: str, password: str) -> bool:
    """One HR login, made once. create_user(email, password) -> user id (the auth admin API). False: already there."""
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if conn.execute("select 1 from public.profiles where role = 'hr' limit 1").fetchone():
            return False
        user_id = create_user(email, password)
        conn.execute("insert into public.profiles (id, role, full_name) values (%s, 'hr', 'HR Workshop')", (user_id,))
    print(f"akun HR dibuat: {email}", flush=True)
    return True


def _admin_create_user(email: str, password: str) -> str:
    from app.auth import supabase
    for _ in range(20):  # auth can answer the db check a moment before its HTTP side is up
        try:
            res = supabase().auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
            return res.user.id
        except Exception as e:  # noqa: BLE001 - printed, retried, then the start fails loudly
            print(f"membuat akun HR belum bisa: {e}", flush=True)
            time.sleep(3)
    sys.exit("Akun HR tidak bisa dibuat. Cek: podman pod logs hr-workshop")


def main() -> None:
    wait_for_supabase(time.monotonic() + WAIT_SECONDS)
    migrate.main()
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute("notify pgrst, 'reload schema'")  # PostgREST started before our tables existed
    if os.environ.get("WORKSHOP_SEED_HR") == "true":
        seed_hr(_admin_create_user, os.environ["WORKSHOP_HR_EMAIL"], os.environ["WORKSHOP_HR_PASSWORD"])
    sys.stdout.flush()  # exec drops anything still buffered, e.g. the migration lines
    os.execvp("uvicorn", ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"])


if __name__ == "__main__":
    main()
