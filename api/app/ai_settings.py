"""The AI model HR picks in Pengaturan: OpenRouter model id, API key, its prices and the structured-output
method. A saved choice overrides api/.env; clearing it falls back to .env. Applied onto `settings`, so every caller
(get_llm, the cost report, ai_runs.model) reads the current choice.
shortcut: the choice is applied per API process at startup and on save; with several workers, restart after a change."""
from app import db
from app.config import settings

KEY = "ai_model"
FIELDS = ("llm_model", "openrouter_api_key", "llm_input_usd_per_m", "llm_output_usd_per_m", "llm_structured_method")
_ENV = {f: getattr(settings, f) for f in FIELDS}  # the .env values, the fallback


def env(field: str):
    return _ENV[field]


def apply(saved: dict | None) -> None:
    saved = saved or {}
    for f in FIELDS:
        value = saved.get(f)
        setattr(settings, f, _ENV[f] if value in (None, "") else value)


async def load() -> None:
    apply(await db.get_setting(KEY))


def view(saved: dict | None) -> dict:
    """What Pengaturan shows. The key is write-only: only whether one is set."""
    return {
        "model": settings.llm_model, "key_set": bool(settings.openrouter_api_key),
        "input_usd_per_m": settings.llm_input_usd_per_m, "output_usd_per_m": settings.llm_output_usd_per_m,
        "structured_method": settings.llm_structured_method,
        "source": "pengaturan" if saved and any(saved.get(f) not in (None, "") for f in FIELDS) else "env",
    }
