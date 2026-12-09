"""The CV portal over MCP, configured in Pengaturan and pulled from the assistant chat. The real mcp-cv server from
this repo runs in the test, over Streamable HTTP with its bearer token."""
import asyncio
import importlib.util
import json
import socket
from pathlib import Path

import pytest
import pytest_asyncio
import uvicorn
from langchain_core.messages import AIMessage, ToolMessage

from app import db, portal_mcp, storage
from app.config import settings
from app.pipeline import runner
from tests.conftest import _open_job
from tests.test_chat_actions import _call, _card, _confirm, _count
from tests.test_chat_api import _session, sse

TOKEN = "t" * 40


@pytest_asyncio.fixture
async def mcp_cv():
    """The repo's mcp-cv served on a free local port; yields its /mcp URL."""
    spec = importlib.util.spec_from_file_location("mcp_cv_server", Path(__file__).parents[2] / "mcp-cv" / "server.py")
    server_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server_mod)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(server_mod.protected_http_app(TOKEN, None), host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    await task


async def _set(client, **body):
    return await client.put("/settings/portal", json={"url": "", **body})


async def test_settings_keep_the_token_write_only(client, as_user, hr_user, ceo_user):
    as_user(hr_user)
    assert (await client.get("/settings/portal")).json() == {
        "url": "", "token_set": False, "source": None, "dummy_email": "", "dummy_email_source": None,
    }
    r = await _set(client, url="https://cv.example.com/mcp", token=TOKEN)
    assert r.json() == {
        "url": "https://cv.example.com/mcp", "token_set": True, "source": "pengaturan",
        "dummy_email": "", "dummy_email_source": None,
    }
    assert TOKEN not in r.text and TOKEN not in (await client.get("/settings/portal")).text
    r = await _set(client, url="https://cv.example.com/v2/mcp")  # same place, no token given: the saved one stays
    assert r.json()["token_set"] is True and (await db.get_setting(portal_mcp.KEY))["token"] == TOKEN
    assert (await _set(client, url="https://cv.example.com/v2/mcp", clear_token=True)).json()["token_set"] is False
    await _set(client, url="https://cv.example.com/mcp", token=TOKEN)
    r = await _set(client, url="https://elsewhere.example/mcp")  # a new address never inherits the token
    assert r.json()["token_set"] is False and (await db.get_setting(portal_mcp.KEY))["token"] == ""
    for bad in ("http://cv.example.com/mcp", "ftp://x", "https://user:pw@cv.example.com"):
        assert (await _set(client, url=bad)).status_code == 422
    assert (await _set(client, url="http://localhost:8765/mcp")).status_code == 200  # a local portal while testing
    assert (await _set(client, url="https://cv.example.com/mcp", token="short")).status_code == 422
    as_user(ceo_user)
    assert (await client.get("/settings/portal")).status_code == 403


async def test_the_connection_test_talks_mcp_to_the_real_portal(client, as_user, hr_user, mcp_cv):
    as_user(hr_user)
    assert (await client.post("/settings/portal/test")).status_code == 502  # nothing set yet
    await _set(client, url=mcp_cv, token="x" * 40)
    r = await client.post("/settings/portal/test")
    assert r.status_code == 502 and "token" in r.json()["detail"]
    await _set(client, url=mcp_cv, token=TOKEN)
    assert (await client.post("/settings/portal/test")).json() == {"total": 2000, "positions": 74}


async def test_the_assistant_pulls_cvs_into_a_job_after_confirm(client, as_user, hr_user, pipeline, scripted_chat, mcp_cv, monkeypatch):
    stored = {}

    async def fake_upload(path, data, mime):
        stored[path] = data
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    started = []
    monkeypatch.setattr(runner, "start_screening", started.append)
    job_id = await _open_job()  # "Finance Manager", a portal position
    as_user(hr_user)
    await _set(client, url=mcp_cv, token=TOKEN)
    sid, events, card = await _card(client, scripted_chat, _call("import_from_portal", {"job_id": job_id, "position": "Finance Manager", "count": 8}))
    assert card["kind"] == "portal_import" and card["summary"] == "Masukkan 8 kandidat dari portal ke Finance Manager?"
    assert await _count("applications") == 0  # a card only
    body = (await _confirm(client, card["id"])).json()
    assert body["status"] == "done" and len(body["result"]["done"]) == 8 and len(started) == 8
    assert all(data.startswith(b"%PDF") for data in stored.values())
    async with db.pool.connection() as conn:
        rows = await (await conn.execute("select source, external_id, contact_override from applications")).fetchall()
    assert {r["source"] for r in rows} == {"portal"} and all(r["external_id"].startswith(f"mcp-cv:{job_id}:CV-") for r in rows)
    assert all(r["contact_override"]["email"] and "phone" not in r["contact_override"] for r in rows)
    # a second pull leaves out the CVs this job already has
    _, _, again = await _card(client, scripted_chat, _call("import_from_portal", {"job_id": job_id, "position": "Finance Manager", "count": 8}))
    assert not set(i["id"] for i in again["items"]) & {r["external_id"].rsplit(":", 1)[1] for r in rows}


async def test_my_whatsapp_goes_on_the_first_cv_only_when_asked(client, as_user, hr_user, pipeline, scripted_chat, mcp_cv, monkeypatch):
    async def fake_upload(path, data, mime):
        pass
    monkeypatch.setattr(storage, "upload_cv", fake_upload)
    monkeypatch.setattr(runner, "start_screening", lambda _: None)
    job_id = await _open_job()
    as_user(hr_user)
    await _set(client, url=mcp_cv, token=TOKEN)
    args = {"job_id": job_id, "position": "Finance Manager", "count": 3, "use_my_whatsapp": True}
    model = scripted_chat(AIMessage(content="", tool_calls=[_call("import_from_portal", args)]), AIMessage(content="ok"))
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "pakai nomor saya"})
    assert "TEST_WA_NUMBER" in json.loads([m for m in model.calls[1] if isinstance(m, ToolMessage)][0].content)["error"]
    monkeypatch.setattr(settings, "test_wa_number", "0812 3456 7890")
    _, _, card = await _card(client, scripted_chat, _call("import_from_portal", args))
    assert card["summary"].endswith("memakai nomor WhatsApp Anda.")
    await _confirm(client, card["id"])
    async with db.pool.connection() as conn:
        rows = await (await conn.execute("select external_id, contact_override from applications")).fetchall()
    with_phone = [r for r in rows if "phone" in r["contact_override"]]
    assert len(with_phone) == 1 and with_phone[0]["external_id"].endswith(card["items"][0]["id"])


async def test_bad_requests_make_no_card(client, as_user, hr_user, scripted_chat, mcp_cv):
    job_id = await _open_job()
    as_user(hr_user)
    calls = [
        _call("import_from_portal", {"job_id": job_id, "position": "Finance Manager", "count": 0}, "c1"),
        _call("import_from_portal", {"job_id": job_id, "position": "Astronaut"}, "c2"),
        _call("import_from_portal", {"job_id": job_id, "position": "Finance Manager"}, "c3"),  # portal not set yet
    ]
    model = scripted_chat(AIMessage(content="", tool_calls=calls), AIMessage(content="ok"))
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "ambil"})
    answers = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert all("error" in a for a in answers) and "Pengaturan" in answers[2]["error"]
    assert await _count("pending_actions") == 0


async def test_the_env_address_saved_as_is_keeps_its_env_token(client, as_user, hr_user, monkeypatch):
    monkeypatch.setattr(settings, "mcp_cv_url", "https://cv.example.com/mcp")
    monkeypatch.setattr(settings, "mcp_cv_token", TOKEN)
    as_user(hr_user)
    assert (await client.get("/settings/portal")).json() == {
        "url": "https://cv.example.com/mcp", "token_set": True, "source": "env",
        "dummy_email": "", "dummy_email_source": None,
    }
    r = await _set(client, url="https://cv.example.com/mcp")  # HR presses Simpan on the prefilled form
    assert r.json()["token_set"] is True and (await portal_mcp.config())["token"] == TOKEN


async def test_only_a_catalog_position_reaches_the_portal(client, as_user, hr_user, scripted_chat, mcp_cv):
    job_id = await _open_job()
    as_user(hr_user)
    await _set(client, url=mcp_cv, token=TOKEN)
    call = _call("import_from_portal", {"job_id": job_id, "position": "Ani, ani@example.com, 0812"})
    model = scripted_chat(AIMessage(content="", tool_calls=[call]), AIMessage(content="ok"))
    sid = await _session(client)
    await sse(client, f"/chat/sessions/{sid}/messages", {"text": "ambil"})
    [answer] = [json.loads(m.content) for m in model.calls[1] if isinstance(m, ToolMessage)]
    assert "portal_catalog" in answer["error"] and await _count("pending_actions") == 0


def _load_mcp_cv():
    spec = importlib.util.spec_from_file_location("mcp_cv_server_test", Path(__file__).parents[2] / "mcp-cv" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_mcp_cv_email_defaults_when_empty(monkeypatch):
    monkeypatch.delenv("MCP_CV_EMAIL", raising=False)
    mod = _load_mcp_cv()
    by_id = {cv["id"]: cv for cv in mod.CVS}
    assert len(mod.CVS) == 2000
    assert by_id["CV-0001"]["email"] == "candidate0001@example.invalid"
    assert by_id["CV-1001"]["email"] == "dani.desmonda+talent-pool-1001@gmail.com"


def test_mcp_cv_email_overrides_all_2000_cvs_with_unique_aliases(monkeypatch):
    monkeypatch.setenv("MCP_CV_EMAIL", "kevin@gmail.com")
    mod = _load_mcp_cv()
    by_id = {cv["id"]: cv for cv in mod.CVS}
    assert len(mod.CVS) == 2000
    assert len({cv["email"] for cv in mod.CVS}) == 2000
    assert by_id["CV-0001"]["email"] == "kevin+cv-0001@gmail.com"
    assert "kevin+cv-0001@gmail.com" in by_id["CV-0001"]["cv_text"]
    assert by_id["CV-1001"]["email"] == "kevin+talent-pool-1001@gmail.com"
    assert "kevin+talent-pool-1001@gmail.com" in by_id["CV-1001"]["cv_text"]


def test_mcp_cv_email_handles_existing_plus_tag_and_rejects_invalid(monkeypatch):
    monkeypatch.delenv("MCP_CV_EMAIL", raising=False)
    mod = _load_mcp_cv()
    batch1 = {cv["id"]: cv for cv in mod.make_cvs("kevin+hr@gmail.com")}
    batch2 = {cv["id"]: cv for cv in mod.make_sample_cvs(list(batch1.values()), "kevin+hr@gmail.com")}
    assert batch1["CV-0001"]["email"] == "kevin+hr-cv-0001@gmail.com"
    assert batch2["CV-1001"]["email"] == "kevin+hr-talent-pool-1001@gmail.com"
    for bad in ("not-an-email", "a@b", "a b@gmail.com", "@gmail.com", "a@b@c.com"):
        with pytest.raises(ValueError):
            mod.make_cvs(bad)


def test_portal_mcp_apply_dummy_email_rewrites_email_and_cv_text():
    cvs = [
        {"id": "CV-0001", "email": "candidate0001@example.invalid", "cv_text": "Ani\nJakarta | candidate0001@example.invalid\nTarget"},
        {"id": "CV-1001", "email": "dani.desmonda+talent-pool-1001@gmail.com", "cv_text": "Budi\nBandung | dani.desmonda+talent-pool-1001@gmail.com"},
    ]
    rewritten = portal_mcp.apply_dummy_email(cvs, "kevin@gmail.com")
    assert rewritten[0]["email"] == "kevin+cv-0001@gmail.com"
    assert "kevin+cv-0001@gmail.com" in rewritten[0]["cv_text"]
    assert "candidate0001@example.invalid" not in rewritten[0]["cv_text"]
    assert rewritten[1]["email"] == "kevin+cv-1001@gmail.com"
    assert "kevin+cv-1001@gmail.com" in rewritten[1]["cv_text"]
    assert portal_mcp.alias_email("kevin+hr@gmail.com", "CV-0007") == "kevin+hr-cv-0007@gmail.com"


async def test_portal_dummy_email_settings_validate_and_allow_env_url(monkeypatch):
    from app.auth import User, current_user
    from app.main import app
    import httpx

    saved = {}
    monkeypatch.setattr(settings, "mcp_cv_url", "http://mcp-cv:8000/mcp")
    monkeypatch.setattr(settings, "mcp_cv_token", TOKEN)
    monkeypatch.setattr(settings, "mcp_cv_email", "env@gmail.com")

    async def get_setting(key):
        return saved.get(key)

    async def set_setting(key, value, user_id):
        saved[key] = value

    monkeypatch.setattr(db, "get_setting", get_setting)
    monkeypatch.setattr(db, "set_setting", set_setting)
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: User(id="hr-1", role="hr"))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            initial = (await client.get("/settings/portal")).json()
            assert initial == {
                "url": "http://mcp-cv:8000/mcp", "token_set": True, "source": "env",
                "dummy_email": "env@gmail.com", "dummy_email_source": "env",
            }
            bad = await client.put("/settings/portal", json={"url": "http://mcp-cv:8000/mcp", "dummy_email": "not-an-email"})
            assert bad.status_code == 422
            ok = await client.put("/settings/portal", json={"url": "http://mcp-cv:8000/mcp", "dummy_email": "kevin@gmail.com"})
            assert ok.status_code == 200
            assert ok.json()["dummy_email"] == "kevin@gmail.com"
            assert ok.json()["dummy_email_source"] == "pengaturan"
            assert ok.json()["token_set"] is True
            restored = await client.put("/settings/portal", json={"url": "http://mcp-cv:8000/mcp", "clear_dummy_email": True})
            assert restored.status_code == 200
            assert restored.json()["dummy_email"] == "env@gmail.com"
            assert restored.json()["dummy_email_source"] == "env"
    finally:
        app.dependency_overrides.clear()
