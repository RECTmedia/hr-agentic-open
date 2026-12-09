from app import db
from app.config import settings
from app.pipeline import runner


async def test_demo_refuses_the_offer_action(client, hr_user, as_user, app_id, monkeypatch):
    monkeypatch.setattr(settings, "demo_stop_at_interview", True)
    await runner.run_screening(app_id)
    as_user(hr_user)
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "offer"})
    assert r.status_code == 409 and r.json() == {"detail": "Penawaran dimatikan di demo ini"}
    assert (await db.get_application(app_id))["stage"] == "needs_review"
    r = await client.post(f"/applications/{app_id}/actions", json={"action": "reject"})  # other actions still work
    assert r.status_code == 200
