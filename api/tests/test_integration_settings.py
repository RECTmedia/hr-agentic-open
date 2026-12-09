import hashlib
import hmac

import httpx
import pytest

from app import db, email, integration_settings, whatsapp
from app.auth import User, current_user
from app.config import settings
from app.main import app


@pytest.fixture
async def integrations(monkeypatch):
    env = dict.fromkeys(integration_settings._ENV, "") | {
        "email_from": "Workshop <hr@company.com>",
        "email_redirect_to": "workshop@company.com",
        "calcom_webhook_secret": "cal-environment-secret",
        "openwa_url": "https://original.company.com/api",
        "openwa_api_key": "wa-environment-key",
    }
    monkeypatch.setattr(integration_settings, "_ENV", env)
    for field, value in env.items():
        monkeypatch.setattr(settings, field, value)
    monkeypatch.setattr(settings, "calcom_api_key", "")
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(email.resend, "api_key", "")
    saved = {}

    async def get_setting(key):
        return saved.get(key)

    async def set_setting(key, value, user_id):
        assert user_id == "staff-id"
        saved[key] = value

    monkeypatch.setattr(db, "get_setting", get_setting)
    monkeypatch.setattr(db, "set_setting", set_setting)
    user = User(id="staff-id", role="hr")
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: user)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield client, user, env


async def test_resend_settings_keep_unedited_secrets_and_allow_blank_redirect(integrations, monkeypatch):
    client, user, env = integrations
    path = "/settings/integrations/resend"
    user.role = "ceo"
    assert (await client.get(path)).status_code == 403
    assert (await client.put(path, json={"email_redirect_to": ""})).status_code == 403
    user.role = "hr"

    api_key, secret = "re_saved_key", "whsec_saved_secret"
    updated = await client.put(path, json={
        "resend_api_key": api_key,
        "email_from": "Rekrutmen <jobs@company.com>",
        "email_redirect_to": "",
        "resend_webhook_secret": secret,
    })
    assert updated.status_code == 200
    assert updated.json()["sources"]["resend_webhook_secret"] == "pengaturan"
    assert api_key not in updated.text and secret not in updated.text
    assert api_key not in (await client.get(path)).text
    assert (await client.put(path, json={"resend_api_key": ""})).status_code == 200
    assert settings.resend_api_key == api_key

    integration_settings.apply("resend", {})
    await integration_settings.load()
    assert settings.resend_webhook_secret == secret and settings.email_redirect_to == ""
    sent = []
    monkeypatch.setattr(email.resend.Emails, "send", sent.append)
    await email.send_email(["candidate@company.com"], "Test", "Test")
    assert sent[0]["from"] == "Rekrutmen <jobs@company.com>"
    assert sent[0]["to"] == ["candidate@company.com"]
    assert (await client.put(path, json={"email_redirect_to": None})).status_code == 200
    assert settings.email_redirect_to == env["email_redirect_to"]
    bad_key = "re_key with whitespace"
    invalid = await client.put(path, json={"resend_api_key": bad_key})
    assert invalid.status_code == 422 and bad_key not in invalid.text
    assert settings.resend_api_key == api_key


async def test_calcom_webhook_settings_preserve_existing_interview_configuration(integrations, monkeypatch):
    client, _, env = integrations
    path = "/settings/calcom"
    key = "cal_live_existing"
    await client.put(path, json={"api_key": key, "length": 45})
    secret = "cal-webhook-secret-from-settings"
    updated = await client.put(path, json={"webhook_secret": secret, "length": 45})
    assert updated.status_code == 200 and secret not in updated.text and key not in updated.text
    assert updated.json() == {"key_set": True, "length": 45, "source": "pengaturan", "webhook_secret_source": "pengaturan"}
    assert (await client.put(path, json={"length": 60})).json()["webhook_secret_source"] == "pengaturan"

    async def stored(*_):
        return None

    monkeypatch.setattr(db, "store_calcom_event", stored)
    monkeypatch.setattr(db, "unhandled_calcom_event", stored)
    content = b"{}"
    signature = hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()
    accepted = await client.post("/webhooks/calcom", content=content, headers={"X-Cal-Signature-256": signature})
    assert accepted.status_code == 200
    await client.put(path, json={"webhook_secret": None, "length": 60})
    assert settings.calcom_webhook_secret == env["calcom_webhook_secret"]
    assert (await client.get(path)).json()["webhook_secret_source"] == "env"


async def test_openwa_keys_stay_with_their_server_when_the_url_changes(integrations):
    client, _, env = integrations
    path = "/settings/integrations/openwa"
    env["openwa_url"] = "https://user:url-secret@original.company.com/api"
    assert (await client.get(path)).json()["values"]["openwa_url"] == "https://original.company.com/api"
    new_key = "wa-saved-key"
    await client.put(path, json={"openwa_api_key": new_key})
    assert settings.openwa_api_key == new_key
    env["openwa_url"] = "https://replacement.company.com/api"
    await integration_settings.load()
    assert settings.openwa_api_key == ""

    url = "https://third.company.com/api"
    secret = "openwa-webhook-secret-from-settings"
    session = "b450083b-3bb8-4603-9dcc-108fde7ce4f0"
    updated = await client.put(path, json={
        "openwa_url": url, "openwa_api_key": new_key, "openwa_session": session, "whatsapp_webhook_secret": secret,
    })
    assert updated.status_code == 200 and new_key not in updated.text and secret not in updated.text
    assert whatsapp.configured() and whatsapp.session_id() == session
    sig = "sha256=" + hmac.new(secret.encode(), b"{}", hashlib.sha256).hexdigest()
    assert whatsapp.signed(b"{}", sig)
    assert (await client.put(path, json={"openwa_url": "file:///etc/passwd"})).status_code == 422
    assert settings.openwa_url == url
    updated = await client.put(path, json={"openwa_url": "https://fourth.company.com/api"})
    assert updated.json()["sources"]["openwa_api_key"] is None
    assert settings.openwa_api_key == ""
    await client.put(path, json={"openwa_url": None})
    assert settings.openwa_api_key == env["openwa_api_key"]


async def test_openwa_phone_filter_settings_update_live_and_validate(integrations, monkeypatch):
    client, _, env = integrations
    path = "/settings/integrations/openwa"
    env["whatsapp_allowed_numbers"] = ""
    monkeypatch.setattr(settings, "whatsapp_allow_all_numbers", False)
    integration_settings.apply("openwa", {})

    view = (await client.get(path)).json()
    assert view["values"]["whatsapp_allowed_numbers"] == ""
    assert "whatsapp_allow_all_numbers" not in view["values"]
    assert not whatsapp.accepts_inbound()

    bad = await client.put(path, json={"whatsapp_allowed_numbers": "0812-3456-7890, not-a-phone"})
    assert bad.status_code == 422
    assert (await client.put(path, json={"whatsapp_allow_all_numbers": True})).status_code == 422

    saved = await client.put(path, json={"whatsapp_allowed_numbers": "0812-3456-7890; +62 857 1111 2222"})
    assert saved.status_code == 200
    assert saved.json()["values"]["whatsapp_allowed_numbers"] == "0812-3456-7890, +62 857 1111 2222"
    assert saved.json()["sources"]["whatsapp_allowed_numbers"] == "pengaturan"
    assert whatsapp.accepts_from("+6281234567890")
    assert whatsapp.accepts_from("+6285711112222")
    assert not whatsapp.accepts_from("+6289900001111")

    restored = await client.put(path, json={"whatsapp_allowed_numbers": None})
    assert restored.status_code == 200
    assert restored.json()["values"]["whatsapp_allowed_numbers"] == ""
    assert not whatsapp.accepts_inbound()
