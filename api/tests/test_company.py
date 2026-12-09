"""Company name and logo in Pengaturan, shown on /karir and used in candidate messages."""
import base64

import pytest

from app import company
from app.config import settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _url(data: bytes, label: str = "image/png") -> str:
    return f"data:{label};base64,{base64.b64encode(data).decode()}"


@pytest.fixture(autouse=True)
def env_name(monkeypatch):
    monkeypatch.setattr(company, "_ENV_NAME", "PT Env")
    monkeypatch.setattr(settings, "company_name", "PT Env")


async def test_name_and_logo_reach_karir_and_fall_back_to_env(client, as_user, hr_user, ceo_user):
    assert (await client.get("/public/jobs")).json()["logo"] is None
    as_user(hr_user)
    r = await client.put("/settings/company", json={"name": "  PT Latihan  ", "logo": _url(PNG, "image/gif")})
    assert r.status_code == 200 and r.json()["effective_name"] == "PT Latihan" and r.json()["logo"].startswith("data:image/png")
    pub = (await client.get("/public/jobs")).json()
    assert pub["company"] == "PT Latihan" and pub["logo"].startswith("/public/logo?v=")
    img = await client.get("/public/logo")
    assert img.content == PNG and img.headers["content-type"] == "image/png" and img.headers["x-content-type-options"] == "nosniff"
    await client.put("/settings/company", json={"name": "PT Lain"})  # no logo given: kept
    assert (await client.get("/public/logo")).status_code == 200
    await client.put("/settings/company", json={"name": "", "clear_logo": True})
    assert settings.company_name == "PT Env" and (await client.get("/public/logo")).status_code == 404
    as_user(ceo_user)
    assert (await client.put("/settings/company", json={"name": "x"})).status_code == 403


async def test_only_small_png_jpeg_or_webp_logos(client, as_user, hr_user):
    as_user(hr_user)
    svg = _url(b"<svg onload='alert(1)'/>", "image/svg+xml")
    for bad, why in ((svg, "PNG, JPG"), (_url(PNG + b"\x00" * company.MAX_LOGO_BYTES), "300 KB"), ("not a data url", "gambar")):
        r = await client.put("/settings/company", json={"name": "PT", "logo": bad})
        assert r.status_code == 422 and why in r.json()["detail"]


async def test_the_saved_name_is_applied_at_startup(client):
    from app import db
    await db.set_setting(company.KEY, {"name": "PT Tersimpan"}, None)
    await company.load()
    assert settings.company_name == "PT Tersimpan"
