"""Interview booking pages made in Cal.com when a job opens (API v2, mocked)."""
import json

import httpx
import pytest

from app import calcom_api, db
from app.ai.schemas import Checklist, ChecklistItem
from tests.conftest import _open_job

KEY = "cal_live_" + "x" * 30


@pytest.fixture
def calcom(monkeypatch):
    seen = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/v2/me":
            return httpx.Response(200, json={"status": "success", "data": {"username": "hr-rect"}})
        body = json.loads(req.content)
        return httpx.Response(201, json={"status": "success", "data": {
            "id": 7, "slug": body["slug"], "bookingUrl": f"https://cal.com/hr-rect/{body['slug']}"}})
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(handle))
    return seen


async def _draft(title="Finance Manager") -> str:
    job = await db.create_job(title, "Excel", "Rapi", Checklist(items=[ChecklistItem(id="m1", kind="must", text="Excel")], excluded=[]), None)
    return str(job["id"])


async def test_settings_keep_the_key_hidden_and_test_shows_the_username(client, as_user, hr_user, ceo_user, calcom):
    as_user(hr_user)
    view = (await client.get("/settings/calcom")).json()
    assert (view["key_set"], view["length"], view["source"]) == (False, 30, None)
    assert (await client.put("/settings/calcom", json={"api_key": "not-a-cal-key"})).status_code == 422
    r = await client.put("/settings/calcom", json={"api_key": KEY, "length": 45})
    assert r.json() == {"key_set": True, "length": 45, "source": "pengaturan", "webhook_secret_source": None} and KEY not in r.text
    assert (await client.post("/settings/calcom/test")).json() == {"username": "hr-rect"}
    assert calcom[-1].headers["Authorization"] == f"Bearer {KEY}"
    as_user(ceo_user)
    assert (await client.get("/settings/calcom")).status_code == 403


async def test_opening_a_job_makes_its_booking_page(client, as_user, hr_user, calcom):
    as_user(hr_user)
    await client.put("/settings/calcom", json={"api_key": KEY, "length": 45})
    job_id = await _draft("Finance Manager")
    r = await client.post(f"/jobs/{job_id}/lock")
    slug = calcom_api.slug_for("Finance Manager", job_id)
    assert r.json()["interview_link"] == f"https://cal.com/hr-rect/{slug}" and slug.startswith("wawancara-finance-manager-")
    made = calcom[-1]
    assert made.headers["cal-api-version"] == "2026-06-12"
    sent = json.loads(made.content)
    assert (sent["title"], sent["slug"], sent["lengthInMinutes"]) == ("Wawancara Finance Manager", slug, 45)
    assert (await db.get_job(job_id))["interview_link"] == f"https://cal.com/hr-rect/{slug}"


async def test_no_key_or_a_failing_calcom_never_stops_a_job_opening(client, as_user, hr_user, monkeypatch):
    as_user(hr_user)
    job_id = await _draft()
    assert (await client.post(f"/jobs/{job_id}/lock")).json()["interview_link"] is None  # no key: nothing made
    await client.put("/settings/calcom", json={"api_key": KEY})
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(lambda req: httpx.Response(500, json={})))
    other = await _draft("Admin")
    r = await client.post(f"/jobs/{other}/lock")
    assert r.status_code == 200 and r.json()["interview_link"] is None and (await db.get_job(other))["status"] == "open"


async def test_the_board_button_makes_or_replaces_the_link_and_explains_failures(client, as_user, hr_user, calcom, monkeypatch):
    as_user(hr_user)
    job_id = await _open_job()  # already has https://cal.com/ceo+hr
    r = await client.post(f"/jobs/{job_id}/interview-link/auto")
    assert r.status_code == 502 and "Pengaturan" in r.json()["detail"]  # no key yet
    await client.put("/settings/calcom", json={"api_key": KEY})
    r = await client.post(f"/jobs/{job_id}/interview-link/auto")
    assert r.json()["interview_link"].startswith("https://cal.com/hr-rect/wawancara-")
    monkeypatch.setattr(calcom_api, "_http", httpx.MockTransport(lambda req: httpx.Response(401, json={})))
    r = await client.post(f"/jobs/{job_id}/interview-link/auto")
    assert r.status_code == 502 and "API key" in r.json()["detail"]


def test_slugs_are_readable_and_unique_per_job():
    assert calcom_api.slug_for("Finance Manager (uji coba)!", "b183ef18-71e3") == "wawancara-finance-manager-uji-coba-b183ef"
    assert calcom_api.slug_for("???", "1234567890") == "wawancara-lowongan-123456"
