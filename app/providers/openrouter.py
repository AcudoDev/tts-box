from __future__ import annotations

import io
import re
import time
import wave
from datetime import date

import httpx

from app.dates import set_added
from app.pricing import set_rate
from app.providers.base import TTSProvider, Voice, mime_of

URL = "https://openrouter.ai/api/v1/audio/speech"
TIMEOUT = httpx.Timeout(60.0)
MODELS_URL = "https://openrouter.ai/api/v1/models?output_modalities=speech"
_TTL_SECONDS = 3600.0

# The model list, voices and prices are read live from OpenRouter's catalogue
# (GET /api/v1/models?output_modalities=speech) — nothing to maintain by hand.
# Vendors that also have a direct integration here are de-duplicated in voice_catalog.

# 1 000 input characters give ~65 s of speech, i.e. 1 625 audio tokens at 25 tokens/s.
# Used to estimate models billed on their audio output; see _rate_per_1k_chars.
_AUDIO_SECONDS_PER_1K_CHARS = 65
_AUDIO_TOKENS_PER_1K_CHARS = 25 * _AUDIO_SECONDS_PER_1K_CHARS

# Models known to speak a single language although their voice ids don't say so.
_ENGLISH_ONLY_MODELS = ("sesame/", "canopylabs/orpheus", "resembleai/chatterbox-turbo")

# Kokoro voice id = [lang][gender]_[name]; the first letter encodes the language.
_KOKORO_PREFIX_LANG = {
    "a": "en", "b": "en", "e": "es", "f": "fr",
    "h": "hi", "i": "it", "j": "ja", "p": "pt", "z": "zh",
}
# Voxtral presets: "gb_jane_sad", "en_paul_happy", "fr_marie_neutral". Versions 3.x add
# unnamed "voice_3150"-style ids whose language isn't published.
_VOXTRAL_PREFIX_LANG = {"gb": "en", "en": "en", "fr": "fr"}

_LOCALE_RE = re.compile(r"^([a-z]{2})-[A-Z]{2}-")      # "fr-FR-Soleil:MAI-Voice-2"
_SUFFIX_RE = re.compile(r"-([a-z]{2})$")               # "aura-2-agathe-fr"
# "qwen-audio-3.1-tts-flash-aube_fr", "qwen-audio-3.1-tts-flash-brisa_es_mx"
_QWEN_RE = re.compile(r"^qwen-audio-.+-([a-z]+)_([a-z]{2,3})(?:_[a-z]{2})?$")
# "multi_female_myra_cmb_v3_uranus_bigtts" (Seed-TTS: every voice is multilingual)
_SEED_RE = re.compile(r"^multi_(male|female)_(.+?)_v\d+_\w+$")


def _voice_language(model: str, vid: str) -> str | None:
    """Best-effort native language of a voice id; None = generalist (any language)."""
    if model.startswith("hexgrad/kokoro"):
        return _KOKORO_PREFIX_LANG.get(vid[:1])
    if model.startswith("mistralai/voxtral-"):
        return _VOXTRAL_PREFIX_LANG.get(vid.split("_", 1)[0])
    if model.startswith(_ENGLISH_ONLY_MODELS) or vid.startswith("English_"):
        return "en"
    if m := _QWEN_RE.match(vid):
        return m.group(2)
    if m := _LOCALE_RE.match(vid):
        return m.group(1)
    if model.startswith("deepgram/") and (m := _SUFFIX_RE.search(vid)):
        return m.group(1)
    return None


def _voice_name(model: str, vid: str) -> str:
    if model.startswith("deepgram/") and vid.count("-") >= 2:
        return vid.split("-")[-2].capitalize()          # "aura-2-agathe-fr" → "Agathe"
    if _LOCALE_RE.match(vid):
        return vid.split(":")[0].split("-", 2)[2]       # "fr-FR-Soleil:MAI-Voice-2" → "Soleil"
    if vid.startswith("English_"):
        return vid.removeprefix("English_").replace("_", " ")
    if m := _QWEN_RE.match(vid):
        return m.group(1).capitalize()
    if m := _SEED_RE.match(vid):
        return m.group(2).replace("_", " ").capitalize()
    return vid


def _voice_gender(vid: str) -> str | None:
    m = _SEED_RE.match(vid)
    return m.group(1) if m else None


def _voices(model: dict) -> list[Voice]:
    ids = model.get("supported_voices") or []
    if not ids:
        # No named voices: "voice" is optional there, so expose a single "Default"
        # entry (empty id → omitted from the request) instead of hiding the model.
        return [Voice(id="", name="Default")]
    mid = model["id"]
    return [
        Voice(id=v, name=_voice_name(mid, v), language=_voice_language(mid, v),
              gender=_voice_gender(v))
        for v in ids
    ]


def _rate_per_1k_chars(pricing: dict) -> float | None:
    """USD per 1 000 input characters, from OpenRouter's per-unit prices.

    TTS "prompt" is priced per input character. A small "completion" price is per
    audio output token (Gemini, Qwen); a large one is per second of audio (Seed Audio:
    0.0025 in the API, "$0.15 per minute" on its OpenRouter page).
    """
    try:
        prompt = float(pricing.get("prompt") or 0)
        completion = float(pricing.get("completion") or 0)
    except (TypeError, ValueError):
        return None
    per_second = completion >= 1e-4
    units = _AUDIO_SECONDS_PER_1K_CHARS if per_second else _AUDIO_TOKENS_PER_1K_CHARS
    return prompt * 1000 + completion * units


def _is_expired(model: dict) -> bool:
    exp = model.get("expiration_date")
    return bool(exp) and str(exp) <= date.today().isoformat()


# Models that only accept response_format=pcm. Gemini is known up front; any other
# model that rejects mp3 (e.g. HeyGen) is added here the first time it does, and the
# request is retried in pcm — so new pcm-only models need no code change.
_pcm_only_learned: set[str] = set()


def _is_pcm_only(model: str) -> bool:
    return model.startswith("google/gemini-") or model in _pcm_only_learned


def _rejects_mp3(r: httpx.Response) -> bool:
    return r.status_code == 400 and "pcm" in r.text.lower() and "mp3" in r.text.lower()


_PCM_RE = re.compile(r"rate=(\d+).*?channels=(\d+)", re.IGNORECASE)


def _wrap_pcm_as_wav(pcm: bytes, sample_rate: int, channels: int) -> bytes:
    """Wrap raw PCM (signed 16-bit LE by convention) in a WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


class OpenRouterProvider(TTSProvider):
    """OpenRouter TTS — routes to multiple underlying providers via one endpoint."""

    name = "openrouter"
    api_key_env = "OPENROUTER_API_KEY"
    voices_depend_on_model = True

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        self._voices_by_model: dict[str, list[Voice]] = {}
        self._fetched_at = 0.0

    async def list_models(self, *, refresh: bool = False) -> list[str]:
        if refresh or not self._voices_by_model or (
            time.monotonic() - self._fetched_at >= _TTL_SECONDS
        ):
            async with httpx.AsyncClient(timeout=TIMEOUT) as client:
                r = await client.get(
                    MODELS_URL, headers={"authorization": f"Bearer {self.api_key}"}
                )
                r.raise_for_status()
                data = r.json().get("data", [])
            by_model: dict[str, list[Voice]] = {}
            for m in data:
                mid = m.get("id", "")
                if not mid or _is_expired(m):
                    continue
                by_model[mid] = _voices(m)
                set_rate(self.name, mid, _rate_per_1k_chars(m.get("pricing") or {}))
                set_added(self.name, mid, m.get("created"))
            self._voices_by_model = by_model
            self._fetched_at = time.monotonic()
        return list(self._voices_by_model)

    async def list_voices(self, model: str) -> list[Voice]:
        if not self._voices_by_model:
            await self.list_models()
        return list(self._voices_by_model.get(model, []))

    async def synthesize(
        self, text: str, model: str, voice_id: str, language: str | None = None
    ) -> tuple[bytes, str]:
        body = {
            "model": model,
            "input": text,
            "response_format": "pcm" if _is_pcm_only(model) else "mp3",
        }
        if voice_id:  # empty = model's default voice (Fish Audio, Seed Audio)
            body["voice"] = voice_id
        headers = {
            "authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(URL, headers=headers, json=body)
            if body["response_format"] == "mp3" and _rejects_mp3(r):
                _pcm_only_learned.add(model)
                body["response_format"] = "pcm"
                r = await client.post(URL, headers=headers, json=body)
            r.raise_for_status()
            content_type = r.headers.get("content-type", "audio/mpeg")
            audio = r.content

        # If the server returned raw PCM, wrap it in a WAV container so browsers
        # can play the <audio src=...> directly without extra client-side decoding.
        if content_type.lower().startswith("audio/pcm"):
            m = _PCM_RE.search(content_type)
            sample_rate = int(m.group(1)) if m else 24000
            channels = int(m.group(2)) if m else 1
            audio = _wrap_pcm_as_wav(audio, sample_rate, channels)
            return (audio, "audio/wav")

        return (audio, mime_of(r))
