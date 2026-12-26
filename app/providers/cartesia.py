from __future__ import annotations

import httpx

from app.providers.base import TTSProvider, Voice, mime_of

BASE = "https://api.cartesia.ai"
API_VERSION = "2024-11-13"
TIMEOUT = httpx.Timeout(30.0)

# Vérifié le 2026-12-26 (docs.cartesia.ai) : sonic-3.6 = alias stable le plus récent ;
# sonic-3.5 et sonic-3 restent stables, sans date d'arrêt.
# sonic / sonic-2 / sonic-turbo ont été arrêtés en 2026.
_MODELS = ["sonic-3.6", "sonic-3.5", "sonic-3"]


class CartesiaProvider(TTSProvider):
    name = "cartesia"
    api_key_env = "CARTESIA_API_KEY"

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "cartesia-version": API_VERSION,
            "content-type": "application/json",
        }

    async def list_models(self, *, refresh: bool = False) -> list[str]:
        return list(_MODELS)

    async def list_voices(self, model: str) -> list[Voice]:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(f"{BASE}/voices", headers=self._headers())
            r.raise_for_status()
            data = r.json()
        out: list[Voice] = []
        for v in data:
            out.append(Voice(
                id=v["id"],
                name=v["name"],
                language=v.get("language"),
                gender=v.get("gender"),
            ))
        return out

    async def synthesize(
        self, text: str, model: str, voice_id: str, language: str | None = None
    ) -> tuple[bytes, str]:
        body: dict = {
            "model_id": model,
            "transcript": text,
            "voice": {"mode": "id", "id": voice_id},
            "output_format": {
                "container": "mp3",
                "sample_rate": 44100,
                "bit_rate": 128000,
            },
        }
        if language:
            body["language"] = language
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(
                f"{BASE}/tts/bytes",
                headers=self._headers(),
                json=body,
            )
            r.raise_for_status()
            return (r.content, mime_of(r))
