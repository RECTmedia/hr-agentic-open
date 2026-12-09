"""Create a staff user: uv run python scripts/create_user.py <email> <password> <hr|ceo> [full name]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg  # noqa: E402

from app.auth import supabase  # noqa: E402
from app.config import settings  # noqa: E402


def main(email: str, password: str, role: str, full_name: str | None = None) -> None:
    if role not in ("hr", "ceo"):
        sys.exit("role must be hr or ceo")
    res = supabase().auth.admin.create_user(
        {"email": email, "password": password, "email_confirm": True}
    )
    with psycopg.connect(settings.database_url) as conn:
        conn.execute(
            "insert into profiles (id, role, full_name) values (%s, %s, %s)",
            (res.user.id, role, full_name),
        )
    print(f"created {role} {email} ({res.user.id})")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    main(*sys.argv[1:5])
