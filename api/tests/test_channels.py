"""Channel status (6 Dec 2026): WhatsApp (OpenWA session), email sending (Resend domain) and email receiving, checked
hourly; Beranda warns, and HR is emailed once when a channel breaks."""
from datetime import datetime, timedelta, timezone

import pytest
import resend

from app import channels, db, email, whatsapp
from app.config import settings

SESSION = "0d333003-eb12-4f48-a194-c5268184e4ee"


@pytest.fixture
def setup(monkeypatch):
    """WhatsApp and Resend on, with OpenWA's session status and Resend's domains stubbed; staff emails recorded."""
    state = {"wa": {"status": "connected"}, "domains": [{"name": "rectmedia.my.id", "status": "verified"}], "staff": []}
    for k, v in {"openwa_url": "https://openwa.test/api", "openwa_api_key": "k", "openwa_session": SESSION,
                 "resend_api_key": "re_test", "resend_webhook_secret": "whsec_x", "email_from": "HR <hr@rectmedia.my.id>"}.items():
        monkeypatch.setattr(settings, k, v)

    async def session():
        if isinstance(state["wa"], Exception):
            raise state["wa"]
        return state["wa"]

    async def staff(subject, body):
        state["staff"].append(subject)
    monkeypatch.setattr(whatsapp, "session_status", session)
    monkeypatch.setattr(resend.Domains, "list", lambda: {"data": state["domains"]})
    monkeypatch.setattr(email, "send_staff_email", staff)
    return state


async def _inbound_email(days_ago: int):
    async with db.pool.connection() as conn:
        await conn.execute("insert into email_messages (direction, address, body, at) values ('in', 'a@example.com', 'x', %s)",
                           (datetime.now(timezone.utc) - timedelta(days=days_ago),))


async def test_all_good(db_pool, setup):
    await _inbound_email(1)
    s = await channels.check()
    assert (s["whatsapp"]["ok"], s["email_send"]["ok"], s["email_receive"]["ok"]) == (True, True, True)


async def test_a_disconnected_session_is_broken(db_pool, setup):
    setup["wa"] = {"status": "disconnected"}
    s = (await channels.check())["whatsapp"]
    assert s["ok"] is False and "pindai ulang QR" in s["detail"]


async def test_openwa_unreachable_is_broken(db_pool, setup):
    setup["wa"] = whatsapp.WhatsAppError("OpenWA tidak bisa dihubungi (ConnectError)")
    assert (await channels.check())["whatsapp"]["ok"] is False


async def test_whatsapp_not_set_up_is_not_a_failure(db_pool, setup, monkeypatch):
    monkeypatch.setattr(settings, "openwa_url", "")
    assert (await channels.check())["whatsapp"]["ok"] is None


async def test_an_unverified_sending_domain_is_broken(db_pool, setup):
    setup["domains"] = [{"name": "rectmedia.my.id", "status": "pending"}]
    s = (await channels.check())["email_send"]
    assert s["ok"] is False and "rectmedia.my.id" in s["detail"]


async def test_no_email_sender_is_broken(db_pool, setup, monkeypatch):
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "smtp_host", "")
    assert (await channels.check())["email_send"]["ok"] is False


async def test_no_email_for_a_week_is_only_a_hint(db_pool, setup):
    await _inbound_email(9)
    s = (await channels.check())["email_receive"]
    assert s["ok"] is None and "7 hari" in s["detail"]


async def test_receiving_not_set_up_is_broken(db_pool, setup, monkeypatch):
    monkeypatch.setattr(settings, "resend_webhook_secret", "")
    monkeypatch.setattr(settings, "email_webhook_secret", "")
    assert (await channels.check())["email_receive"]["ok"] is False


async def test_hr_is_emailed_once_per_breakage(db_pool, setup):
    setup["wa"] = {"status": "disconnected"}
    await channels.refresh()
    await channels.refresh()
    assert len(setup["staff"]) == 1 and "WhatsApp" in setup["staff"][0]
    setup["wa"] = {"status": "connected"}
    await channels.refresh()
    setup["wa"] = {"status": "disconnected"}
    await channels.refresh()
    assert len(setup["staff"]) == 2


async def test_no_alert_email_when_email_itself_is_broken(db_pool, setup):
    setup["domains"] = []
    await channels.refresh()
    assert setup["staff"] == []  # it could not be sent anyway: Beranda shows it


async def test_the_status_endpoints(client, setup, hr_user, ceo_user, as_user):
    as_user(ceo_user)
    assert (await client.post("/channels/check")).status_code == 403
    r = await client.get("/channels/status")  # nothing stored yet: checked on the spot
    assert r.status_code == 200 and r.json()["whatsapp"]["ok"] is True
    setup["wa"] = {"status": "disconnected"}
    as_user(hr_user)
    r = await client.post("/channels/check")
    assert r.status_code == 200 and r.json()["whatsapp"]["ok"] is False
    assert (await client.get("/channels/status")).json()["whatsapp"]["ok"] is False
