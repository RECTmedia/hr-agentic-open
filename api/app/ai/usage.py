"""Tokens and cost of the AI calls made inside a block. A LangChain callback reads them, so the calls'
return values and error handling stay as they are."""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.tracers.context import register_configure_hook

from app.config import settings

Usage = tuple[int, int]  # (input tokens, output tokens)


class _Handler(UsageMetadataCallbackHandler):
    """Also counts an answer the model cut off or filtered: the SDK raises before on_llm_end, but it was paid for."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = (0, 0)

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        used = getattr(getattr(error, "completion", None), "usage", None)
        if used is not None:
            with self._lock:
                self.failed = (self.failed[0] + (used.prompt_tokens or 0), self.failed[1] + (used.completion_tokens or 0))


# One variable, registered once: get_usage_metadata_callback() registers a new hook per call and never removes it.
_current: ContextVar[_Handler | None] = ContextVar("hr_ai_usage", default=None)
register_configure_hook(_current, inheritable=True)


@contextmanager
def tracked() -> Iterator[_Handler]:
    cb = _Handler()
    token = _current.set(cb)
    try:
        yield cb
    finally:
        _current.reset(token)


def totals(cb: _Handler) -> Usage:
    """Summed over every model the block called (a retry counts: it was paid for)."""
    used = cb.usage_metadata.values()
    return (sum(u.get("input_tokens", 0) for u in used) + cb.failed[0],
            sum(u.get("output_tokens", 0) for u in used) + cb.failed[1])


def cost_usd(usage: Usage | None) -> float | None:
    if usage is None:
        return None
    inp, out = usage
    return round(inp * settings.llm_input_usd_per_m / 1e6 + out * settings.llm_output_usd_per_m / 1e6, 6)
