import hashlib
import hmac
import json
from pathlib import Path

import pytest

from app import db
from app.config import settings

FIXTURES = Path(__file__).parent / "fixtures" / "calcom"


def sign(body: bytes) -> str:
    return hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setattr(settings, "calcom_webhook_secret", "test-secret")


def fixture_body(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


async def post(client, body: bytes, signature: str | None = None, headers: dict | None = None):
    h = {"content-type": "application/json", **(headers or {})}
    if signature is not None:
        h["x-cal-signature-256"] = signature
    return await client.post("/webhooks/calcom", content=body, headers=h)


async def rows() -> list[dict]:
    async with db.pool.connection() as conn:
        cur = await conn.execute("select * from calcom_events")
        return await cur.fetchall()


async def test_webhook_without_secret_configured_is_503(client, monkeypatch):
    monkeypatch.setattr(settings, "calcom_webhook_secret", "")
    body = fixture_body("booking_created.json")
    r = await post(client, body, sign(body))
    assert r.status_code == 503
    assert await rows() == []


async def test_webhook_missing_or_bad_signature_is_401(client, secret):
    body = fixture_body("booking_created.json")
    assert (await post(client, body)).status_code == 401
    assert (await post(client, body, "0" * 64)).status_code == 401
    assert await rows() == []


async def test_webhook_non_ascii_signature_is_401(client, secret):
    body = fixture_body("booking_created.json")
    r = await client.post(
        "/webhooks/calcom",
        content=body,
        headers=[(b"content-type", b"application/json"), (b"x-cal-signature-256", "é".encode("latin-1"))],
    )
    assert r.status_code == 401
    assert await rows() == []


async def test_webhook_over_1_mb_is_413(client, secret):
    body = b"x" * (1_048_576 + 1)
    r = await post(client, body, sign(body))
    assert r.status_code == 413
    assert await rows() == []


async def test_webhook_over_1_mb_without_content_length_is_413(client, secret):
    async def chunks():
        yield b"x" * 1_048_576
        yield b"x"
    r = await client.post("/webhooks/calcom", content=chunks(), headers={"x-cal-signature-256": "0" * 64})
    assert r.status_code == 413


async def test_webhook_signed_non_object_body_is_400(client, secret):
    body = b"[1, 2]"
    assert (await post(client, body, sign(body))).status_code == 400
    body = b"not json"
    assert (await post(client, body, sign(body))).status_code == 400
    assert await rows() == []


async def test_webhook_stores_signed_event(client, secret):
    body = fixture_body("booking_created.json")
    r = await post(client, body, sign(body).upper())  # hex case must not matter
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "stored"
    [row] = await rows()
    assert str(row["id"]) == out["event_id"]
    assert row["trigger"] == "BOOKING_CREATED"
    assert row["payload"] == json.loads(body)
    assert row["body_sha256"] == hashlib.sha256(body).hexdigest()


async def test_duplicate_webhook_body_is_stored_once(client, secret):
    body = fixture_body("booking_cancelled.json")
    first = await post(client, body, sign(body))
    second = await post(client, body, sign(body))
    assert first.json()["status"] == "stored"
    assert second.status_code == 200
    assert second.json() == {"status": "duplicate", "event_id": None}
    assert len(await rows()) == 1


async def test_set_calcom_event_result(db_pool):
    event_id = await db.store_calcom_event("a" * 64, "BOOKING_CREATED", {"x": 1})
    await db.set_calcom_event_result(event_id, None, "unmatched")
    [row] = await rows()
    assert (row["result"], row["application_id"]) == ("unmatched", None)
