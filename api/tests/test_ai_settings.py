"""HR picks the AI model and its OpenRouter key in Pengaturan; .env is the fallback."""
import pytest

from app import ai_settings, db
from app.ai import llm
from app.config import settings

ENV = {"llm_model": "openai/gpt-6-luna", "openrouter_api_key": "sk-or-env-" + "e" * 20,
       "llm_input_usd_per_m": 2.0, "llm_output_usd_per_m": 10.0, "llm_structured_method": "json_schema"}
KEY = "sk-or-v1-" + "k" * 40


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """A known .env, and the real settings back after each test (apply() writes onto settings)."""
    before = {f: getattr(settings, f) for f in ai_settings.FIELDS}
    monkeypatch.setattr(ai_settings, "_ENV", dict(ENV))
    ai_settings.apply(None)
    yield
    for f, v in before.items():
        setattr(settings, f, v)


async def _put(client, **body):
    return await client.put("/settings/ai", json=body)


async def test_a_saved_model_and_key_win_over_env_and_the_key_stays_hidden(client, as_user, hr_user, ceo_user):
    as_user(hr_user)
    view = (await client.get("/settings/ai")).json()
    assert view == {"model": ENV["llm_model"], "key_set": True, "input_usd_per_m": 2.0, "output_usd_per_m": 10.0,
                    "structured_method": "json_schema", "source": "env"}
    r = await _put(client, model="openai/gpt-5.5-mini", api_key=KEY, input_usd_per_m=0.5, output_usd_per_m=2,
                   structured_method="function_calling")
    assert r.status_code == 200 and KEY not in r.text and r.json()["source"] == "pengaturan"
    assert (settings.llm_model, settings.openrouter_api_key, settings.llm_structured_method) == ("openai/gpt-5.5-mini", KEY, "function_calling")
    assert llm.get_llm().model_name == "openai/gpt-5.5-mini"  # every AI step reads it at call time
    assert (await _put(client, model="openai/gpt-5.5-mini")).json()["key_set"] is True  # no key given: kept
    assert settings.openrouter_api_key == KEY
    await _put(client, model="openai/gpt-5.5-mini", clear_key=True)
    assert settings.openrouter_api_key == ENV["openrouter_api_key"]  # cleared: back to .env
    r = await _put(client)  # nothing chosen: all of .env again
    assert r.json()["source"] == "env" and settings.llm_model == ENV["llm_model"] and settings.llm_input_usd_per_m == 2.0
    assert (await _put(client, model="not a model")).status_code == 422
    assert (await _put(client, model="a/b", api_key="short")).status_code == 422
    assert (await _put(client, model="a/b", input_usd_per_m=-1)).status_code == 422
    as_user(ceo_user)
    assert (await client.get("/settings/ai")).status_code == 403


async def test_the_saved_choice_is_applied_at_startup(client):
    await db.set_setting(ai_settings.KEY, {"llm_model": "google/gemini-3-pro", "openrouter_api_key": KEY}, None)
    await ai_settings.load()
    assert settings.llm_model == "google/gemini-3-pro" and settings.openrouter_api_key == KEY
    assert settings.llm_output_usd_per_m == 10.0  # not saved: .env


async def test_the_connection_test_reports_success_and_failure(client, as_user, hr_user, monkeypatch):
    class Fake:
        max_tokens = None

        def __init__(self, fail):
            self.fail = fail

        async def ainvoke(self, _):
            if self.fail:
                raise ConnectionError("down")
            return "OK"
    as_user(hr_user)
    monkeypatch.setattr(llm, "get_llm", lambda: Fake(False))
    assert (await client.post("/settings/ai/test")).json() == {"model": ENV["llm_model"], "ok": True}
    monkeypatch.setattr(llm, "get_llm", lambda: Fake(True))
    r = await client.post("/settings/ai/test")
    assert r.status_code == 502 and "OpenRouter" in r.json()["detail"]


async def test_unchanged_env_values_are_not_frozen_and_the_assistant_is_rebuilt(client, as_user, hr_user, monkeypatch):
    from app.chat import agent as chat_agent
    rebuilt = []
    monkeypatch.setattr(chat_agent, "refresh", lambda: rebuilt.append(settings.llm_model))
    as_user(hr_user)
    r = await _put(client, model=ENV["llm_model"], input_usd_per_m=2.0, output_usd_per_m=10.0, structured_method="json_schema")
    assert r.json()["source"] == "env" and (await db.get_setting(ai_settings.KEY))["llm_model"] is None
    await _put(client, model="openai/gpt-5.5-mini")
    assert rebuilt[-1] == "openai/gpt-5.5-mini"  # the chat agents hold a built client: they get a new one


def test_the_api_starts_without_a_key_and_the_assistant_says_how_to_turn_on(monkeypatch):
    import pytest as _pytest
    from fastapi import HTTPException

    from app.chat import agent as chat_agent
    monkeypatch.setattr(chat_agent, "_agents", {})
    monkeypatch.setattr(chat_agent, "_saver", [])
    monkeypatch.setattr(settings, "openrouter_api_key", "")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    chat_agent.init(None)  # no key: no crash at startup
    with _pytest.raises(HTTPException) as e:
        chat_agent.agent_for("hr")
    assert e.value.status_code == 503 and "Pengaturan" in e.value.detail
    monkeypatch.setattr(settings, "openrouter_api_key", KEY)
    assert chat_agent.agent_for("hr") is not None  # built on first use once a key exists
