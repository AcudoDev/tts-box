from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx

from app.pricing import estimate_cost_usd
from app.providers.base import TTSProvider
from app.voice_catalog import Selection


def format_error(e: Exception) -> str:
    """Produce a human-readable one-line error message.

    For HTTP errors, try to extract a meaningful field from the JSON body
    (some vendors use detail.message, OpenAI/Mistral use error.message, etc.).
    """
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        try:
            payload = e.response.json()
        except ValueError:  # JSONDecodeError is a ValueError subclass
            return f"HTTP {code}: {e.response.text[:120]}".strip()
        if not isinstance(payload, dict):  # a list/str body must not crash the task
            return f"HTTP {code}: {str(payload)[:200]}"
        detail, error = payload.get("detail"), payload.get("error")
        msg = (
            (detail.get("message") if isinstance(detail, dict) else None)
            or (detail if isinstance(detail, str) else None)
            or (error.get("message") if isinstance(error, dict) else None)
            or payload.get("message")
            or str(payload)[:200]
        )
        return f"HTTP {code}: {msg}"
    return f"{type(e).__name__}: {e}"


Status = Literal["done", "error"]


@dataclass
class Result:
    status: Status
    audio: bytes | None = None
    mime: str | None = None
    latency_ms: int | None = None
    error_msg: str | None = None
    cost_usd: float | None = None


# Called with (session_id, selection, result) once a clip is generated or has failed.
OnResult = Callable[[str, Selection, Result], None]


class Synthesizer:
    """Runs generations in the background and hands each result to `on_result`."""

    def __init__(self, on_result: OnResult) -> None:
        self._on_result = on_result
        # Strong refs: asyncio only holds weak refs to running tasks.
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}

    def is_running(self, session_id: str, option_id: str) -> bool:
        return (session_id, option_id) in self._tasks

    def start(self, session_id: str, text: str, sel: Selection, provider: TTSProvider) -> None:
        """Start one clip; ignored if that very clip is already being generated (paid once)."""
        key = (session_id, sel.id)
        if key not in self._tasks:
            self._tasks[key] = asyncio.create_task(self._run(session_id, text, sel, provider))

    async def _run(self, session_id: str, text: str, sel: Selection, provider: TTSProvider) -> None:
        start = time.monotonic()
        try:
            audio, mime = await provider.synthesize(text, sel.model, sel.voice, sel.language)
            res = Result(
                status="done",
                audio=audio,
                mime=mime,
                latency_ms=int((time.monotonic() - start) * 1000),
                cost_usd=estimate_cost_usd(provider.name, sel.model, len(text)),
            )
        except Exception as e:
            res = Result(
                status="error",
                latency_ms=int((time.monotonic() - start) * 1000),
                error_msg=format_error(e),
            )
        try:
            self._on_result(session_id, sel, res)
        except Exception as e:
            print(f"[synthesizer] saving {session_id}/{sel.id} failed: {e}", file=sys.stderr)
        finally:
            del self._tasks[(session_id, sel.id)]
