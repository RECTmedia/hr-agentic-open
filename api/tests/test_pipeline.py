import asyncio

import pytest

from app import db, storage
from app.pipeline import runner
from tests.conftest import UNREADABLE, _screen, legacy_shortlisted, stage_path, wait_for_stage


async def test_screening_moves_to_needs_review(app_id):
    await runner.run_screening(app_id)
    assert (await db.get_application(app_id))["stage"] == "needs_review"
    assert await runner.allowed_actions(app_id) == ["shortlist", "reject"]
    assert await stage_path(app_id) == [None, "screening", "needs_review"]


async def test_unreadable_cv_sets_ai_error(app_id, outcome_unreadable):
    await runner.run_screening(app_id)
    a = await db.get_application(app_id)
    assert a["stage"] == "needs_review" and a["ai_error"] == "unreadable" and a["skills_score"] is None
    assert "rescreen" in await runner.allowed_actions(app_id)


async def test_failed_cv_download_is_unreadable(app_id, monkeypatch):
    async def gone(path):
        raise RuntimeError("storage 404")
    monkeypatch.setattr(storage, "download_cv", gone)
    await runner.run_screening(app_id)
    a = await db.get_application(app_id)
    assert a["stage"] == "needs_review" and a["ai_error"] == "unreadable"
    async with db.pool.connection() as conn:
        cur = await conn.execute("select error from ai_runs where application_id = %s", (app_id,))
        assert (await cur.fetchone())["error"] == "unreadable: Could not read the stored file"


async def test_legacy_shortlisted_waits_for_reject_or_invite(app_id):
    await legacy_shortlisted(app_id)
    assert (await db.get_application(app_id))["stage"] == "shortlisted"
    assert await runner.allowed_actions(app_id) == ["reject", "invite"]


async def test_legacy_shortlisted_reject_undo_returns_to_shortlisted(app_id, hr_user):
    await legacy_shortlisted(app_id)
    for action in ("reject", "undo"):
        await runner.resume(app_id, action, hr_user.id)
    assert (await db.get_application(app_id))["stage"] == "shortlisted"
    assert await runner.allowed_actions(app_id) == ["reject", "invite"]
    assert await stage_path(app_id) == [
        None, "screening", "needs_review", "shortlisted", "rejected_pending", "shortlisted"
    ]


async def test_confirming_reject_notify_sends_once(app_id, hr_user, sent_emails):
    await runner.run_screening(app_id)
    for action in ("shortlist", "reject", "notify"):
        await runner.resume(app_id, action, hr_user.id)
    assert sent_emails == [("a@example.com", "Finance Manager")]
    assert (await db.get_application(app_id))["stage"] == "rejected"
    assert await stage_path(app_id) == [
        None, "screening", "needs_review", "confirming", "rejected_pending", "rejected"
    ]
    with pytest.raises(runner.ActionNotAllowed):
        await runner.resume(app_id, "notify", hr_user.id)


async def test_reject_undo_returns_to_review(app_id, hr_user):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "reject", hr_user.id)
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"
    await runner.resume(app_id, "undo", hr_user.id)
    assert (await db.get_application(app_id))["stage"] == "needs_review"
    assert await runner.allowed_actions(app_id) == ["shortlist", "reject"]


async def test_notify_sends_once_and_ends(app_id, hr_user, sent_emails):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "reject", hr_user.id)
    await runner.resume(app_id, "notify", hr_user.id)
    assert sent_emails == [("a@example.com", "Finance Manager")]
    assert (await db.get_application(app_id))["stage"] == "rejected"
    with pytest.raises(runner.ActionNotAllowed):
        await runner.resume(app_id, "notify", hr_user.id)


async def test_concurrent_actions_only_one_wins(app_id, hr_user):
    await runner.run_screening(app_id)
    results = await asyncio.gather(
        runner.resume(app_id, "reject", hr_user.id),
        runner.resume(app_id, "reject", hr_user.id),
        return_exceptions=True,
    )
    assert sum(isinstance(r, runner.ActionNotAllowed) for r in results) == 1
    assert (await stage_path(app_id)).count("rejected_pending") == 1


async def test_same_email_reuses_candidate(two_app_ids):  # stubbed emails "A@example.com" then "a@example.com"
    for a in two_app_ids:
        await runner.run_screening(a)
    rows = [await db.get_application(a) for a in two_app_ids]
    assert rows[0]["candidate_id"] is not None and rows[0]["candidate_id"] == rows[1]["candidate_id"]


@pytest.mark.parametrize("bad", ["a@b", "two@x.com, three@y.com"])
async def test_invalid_ai_email_is_not_stored(app_id, screen_sequence, bad):
    screen_sequence(_screen(email=bad))
    await runner.run_screening(app_id)
    a = await db.get_application(app_id)
    assert a["candidate_id"] is not None and a["email"] is None


async def test_recover_stuck_reruns_screening(app_id):
    assert await runner.recover_stuck() == 1
    assert await wait_for_stage(app_id, "needs_review", timeout=5)


async def test_rescreen_goes_back_through_screening(app_id, hr_user, screen_sequence):
    screen_sequence(UNREADABLE, _screen())
    await runner.run_screening(app_id)
    await runner.resume(app_id, "rescreen", hr_user.id)
    a = await db.get_application(app_id)
    assert a["stage"] == "needs_review" and a["ai_error"] is None and a["skills_score"] == 80
    assert await stage_path(app_id) == [None, "screening", "needs_review", "screening", "needs_review"]


async def test_crash_during_rescreen_is_recovered(app_id, screen_sequence):
    # by_user=None: no hr_user, whose teardown wipe would race the recovery task
    screen_sequence(UNREADABLE, RuntimeError("worker died"), _screen())
    await runner.run_screening(app_id)
    with pytest.raises(RuntimeError):
        await runner.resume(app_id, "rescreen", None)
    assert (await db.get_application(app_id))["stage"] == "screening"
    assert await runner.recover_stuck() == 1
    assert await wait_for_stage(app_id, "needs_review", timeout=5)


async def test_rescreen_without_email_keeps_hr_email(app_id, screen_sequence):
    screen_sequence(_screen(email=None), _screen(email=None))
    await runner.run_screening(app_id)
    cand = (await db.get_application(app_id))["candidate_id"]
    async with db.pool.connection() as conn:  # HR adds the email (Task 7 adds the endpoint)
        await conn.execute("update candidates set email = 'hr@x.test' where id = %s", (cand,))
    await runner.run_screening(app_id)  # screened again from START; the rescreen action needs an ai_error
    a = await db.get_application(app_id)
    assert a["candidate_id"] == cand and a["email"] == "hr@x.test"


# by_user=None below: no hr_user, whose teardown wipe would race a background retry.
async def _reject_then_failed_notify(app_id):
    await runner.run_screening(app_id)
    await runner.resume(app_id, "reject", None)
    with pytest.raises(RuntimeError):
        await runner.resume(app_id, "notify", None)
    assert (await db.get_application(app_id))["stage"] == "rejected_pending"


async def test_failed_notify_is_retried_by_the_next_notify(app_id, email_fails_once, sent_emails):
    await _reject_then_failed_notify(app_id)
    await runner.resume(app_id, "notify", None)
    assert sent_emails == [("a@example.com", "Finance Manager")]
    assert (await db.get_application(app_id))["stage"] == "rejected"
    assert await runner.allowed_actions(app_id) == []


async def test_recover_stuck_retries_a_failed_node(app_id, email_fails_once, sent_emails):
    await _reject_then_failed_notify(app_id)
    assert await runner.recover_stuck() == 1
    assert await wait_for_stage(app_id, "rejected", timeout=5)
    assert sent_emails == [("a@example.com", "Finance Manager")]


async def _lane(app_id: str) -> tuple:
    a = await db.get_application(app_id)
    return a["lane"], a["lane_reasons"]


async def test_screening_saves_the_lane(app_id):
    await runner.run_screening(app_id)
    assert await _lane(app_id) == ("rekomendasi_kuat", [])


async def test_unreadable_cv_is_perlu_dicek(app_id, outcome_unreadable):
    await runner.run_screening(app_id)
    assert await _lane(app_id) == ("perlu_dicek", [])


async def test_rescreen_updates_the_lane(app_id, hr_user, screen_sequence):
    failed = _screen()
    failed.screen.results[0].status = "not_met"
    screen_sequence(UNREADABLE, failed)
    await runner.run_screening(app_id)
    assert await _lane(app_id) == ("perlu_dicek", [])
    await runner.resume(app_id, "rescreen", hr_user.id)
    assert await _lane(app_id) == ("belum_memenuhi", ["m1"])


async def test_backfill_fills_only_missing_lanes(app_id):
    from scripts.backfill_lane import backfill

    await runner.run_screening(app_id)
    async with db.pool.connection() as conn:
        await conn.execute("update applications set lane = null, lane_reasons = null where id = %s", (app_id,))
    assert await backfill() == 1
    assert await _lane(app_id) == ("rekomendasi_kuat", [])
    async with db.pool.connection() as conn:
        await conn.execute("update applications set lane = 'perlu_dicek' where id = %s", (app_id,))
    assert await backfill() == 0
    assert (await db.get_application(app_id))["lane"] == "perlu_dicek"
