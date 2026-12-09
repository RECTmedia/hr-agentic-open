"""Fill applications.lane for screened rows that have none: uv run python scripts/backfill_lane.py"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from psycopg.types.json import Jsonb  # noqa: E402

from app import db  # noqa: E402
from app.ai.lane import lane  # noqa: E402
from app.ai.schemas import Checklist, CvScreen  # noqa: E402


async def backfill() -> int:
    async with db.pool.connection() as conn:
        rows = await (await conn.execute(
            "select a.id, a.screen, a.ai_error, j.checklist from applications a join jobs j on j.id = a.job_id "
            "where a.lane is null and (a.screen is not null or a.ai_error is not null) and j.checklist is not null"
        )).fetchall()
        for r in rows:
            screen = CvScreen.model_validate(r["screen"]) if r["screen"] else None
            name, reasons = lane(screen, Checklist.model_validate(r["checklist"]), r["ai_error"])
            await conn.execute(
                "update applications set lane = %s, lane_reasons = %s where id = %s and lane is null",
                (name, Jsonb(reasons), r["id"]),
            )
    return len(rows)


async def main() -> None:
    await db.open_pool()
    try:
        print(f"filled {await backfill()} applications")
    finally:
        await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main())
