from __future__ import annotations

import time

import httpx

from app.pricing import set_rate
from app.providers.base import TTSProvider, Voice, mime_of

BASE = "https://api.elevenlabs.io/v1"
TIMEOUT = httpx.Timeout(30.0)

# Models are read live from GET /v1/models (those with can_do_text_to_speech).
# Price: base API rate x model_rates.character_cost_multiplier. The base rate is the same
# on every plan: $0.08 per 1 000 characters for v4, v3 and Multilingual v2, half that for
# Turbo and Flash (elevenlabs.io/pricing/api, checked 2026-12-26).
_USD_PER_1K_CHARS = 0.08
_TTL_SECONDS = 3600.0


class ElevenLabsProvider(TTSProvider):
    name = "elevenlabs"
    api_key_env = "ELEVENLABS_API_KEY"

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        self._models: list[str] = []
        self._fetched_at = 0.0

    async def list_models(self, *, refresh: bool = False) -> list[str]:
        if self._models and not refresh and time.monotonic() - self._fetched_at < _TTL_SECONDS:
            return list(self._models)
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(f"{BASE}/models", headers={"xi-api-key": self.api_key})
            r.raise_for_status()
            data = r.json()
        models: list[str] = []
        for m in data:
            if not m.get("can_do_text_to_speech"):
                continue
            mid = m["model_id"]
            models.append(mid)
            mult = (m.get("model_rates") or {}).get("character_cost_multiplier")
            set_rate(self.name, mid, _USD_PER_1K_CHARS * mult if mult is not None else None)
        self._models, self._fetched_at = models, time.monotonic()
        return list(models)

    async def list_voices(self, model: str) -> list[Voice]:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(
                f"{BASE}/voices",
                headers={"xi-api-key": self.api_key},
            )
            r.raise_for_status()
            data = r.json()
        out: list[Voice] = []
        for v in data.get("voices", []):
            labels = v.get("labels") or {}
            out.append(Voice(
                id=v["voice_id"],
                name=v["name"],
                language=labels.get("language"),
                gender=labels.get("gender"),
            ))
        return out

    async def synthesize(
        self, text: str, model: str, voice_id: str, language: str | None = None
    ) -> tuple[bytes, str]:
        body: dict = {"text": text, "model_id": model}
        if language:
            body["language_code"] = language
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(
                f"{BASE}/text-to-speech/{voice_id}",
                headers={
                    "xi-api-key": self.api_key,
                    "accept": "audio/mpeg",
                },
                json=body,
            )
            r.raise_for_status()
            return (r.content, mime_of(r))
