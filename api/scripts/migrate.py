"""Apply supabase/migrations/*.sql in order, once each (production: the API container runs it before uvicorn).
Locally the Supabase CLI does this; here each applied file is remembered in public.schema_migrations."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg  # noqa: E402

from app.config import settings  # noqa: E402


def main() -> None:
    folder = Path(os.environ.get("MIGRATIONS_DIR") or Path(__file__).resolve().parents[2] / "supabase" / "migrations")
    files = sorted(folder.glob("*.sql"))
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute("create table if not exists public.schema_migrations (version text primary key, applied_at timestamptz default now())")
        conn.execute("alter table public.schema_migrations enable row level security")  # API only
        done = {r[0] for r in conn.execute("select version from public.schema_migrations")}
        for f in files:
            if f.stem in done:
                continue
            with conn.transaction():  # a failed file changes nothing and stops the start
                conn.execute(f.read_text())
                conn.execute("insert into public.schema_migrations (version) values (%s)", (f.stem,))
            print(f"applied {f.name}")
    print(f"migrations up to date ({len(files)} files)")


if __name__ == "__main__":
    main()
