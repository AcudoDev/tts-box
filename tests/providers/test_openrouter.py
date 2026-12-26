import json
import struct

import httpx
import pytest
import respx

from app.dates import model_date
from app.pricing import estimate_cost_usd
from app.providers.openrouter import (
    MODELS_URL,
    OpenRouterProvider,
    _is_pcm_only,
    _wrap_pcm_as_wav,
)

# Trimmed copy of GET /api/v1/models?output_modalities=speech (shape as of 2026-12-18).
CATALOG = {"data": [
    {"id": "google/gemini-3.8-flash-tts", "supported_voices": ["Zephyr", "Kore"],
     "created": 1790121600,
     "pricing": {"prompt": "0.0000005", "completion": "0.000009"}},
    {"id": "mistralai/voxtral-mini-tts-2603",
     "supported_voices": ["en_paul_neutral", "gb_jane_sad", "fr_marie_neutral"],
     "pricing": {"prompt": "0.000016", "completion": "0"}},
    {"id": "hexgrad/kokoro-82m", "supported_voices": ["af_heart", "ff_siwis", "jf_alpha"],
     "pricing": {"prompt": "0.00000099", "completion": "0"}},
    {"id": "canopylabs/orpheus-3b-0.1-ft", "supported_voices": ["tara", "leo"],
     "pricing": {"prompt": "0.000007", "completion": "0"}},
    {"id": "deepgram/aura-2", "supported_voices": ["aura-2-agathe-fr", "aura-2-zeus-en"],
     "pricing": {"prompt": "0.00003", "completion": "0"}},
    {"id": "microsoft/mai-voice-2.1", "supported_voices": ["fr-FR-Soleil:MAI-Voice-2.1"],
     "pricing": {"prompt": "0.000022", "completion": "0"}},
    {"id": "minimax/speech-2.8-hd", "supported_voices": ["English_radiant_girl"],
     "pricing": {"prompt": "0.0001", "completion": "0"}},
    {"id": "fish-audio/s3-pro", "supported_voices": [],
     "pricing": {"prompt": "0.000015", "completion": "0"}},
    {"id": "bytedance-seed/seed-audio-1-5", "supported_voices": ["Tim"],
     "pricing": {"prompt": "0", "completion": "0.0025"}},
    {"id": "mistralai/voxtral-mini-tts-3-1",
     "supported_voices": ["voice_3150", "gb_oliver_sad", "fr_marie_happy"],
     "pricing": {"prompt": "0.000013", "completion": "0"}},
    {"id": "qwen/qwen-audio-3.1-tts-flash",
     "supported_voices": ["Emily_v3.1", "qwen-audio-3.1-tts-flash-aube_fr",
                          "qwen-audio-3.1-tts-flash-brisa_es_mx"],
     "pricing": {"prompt": "0.00000023", "completion": "0.00000187"}},
    {"id": "bytedance-seed/seed-tts-3-0",
     "supported_voices": ["multi_female_myra_cmb_v3_uranus_bigtts"],
     "pricing": {"prompt": "0.00002", "completion": "0"}},
    {"id": "elevenlabs/eleven-v4", "supported_voices": ["x"],
     "pricing": {"prompt": "0.00008", "completion": "0"}},
    {"id": "fish-audio/s1", "supported_voices": [], "expiration_date": "2000-01-01",
     "pricing": {"prompt": "0.000015", "completion": "0"}},
]}


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        r.get(MODELS_URL).mock(return_value=httpx.Response(200, json=CATALOG))
        yield r


@pytest.fixture
def provider(router):
    return OpenRouterProvider(api_key="or-test")


def test_wrap_pcm_writes_valid_wav_header():
    pcm = b"\x00\x00" * 100  # 100 silent samples
    wav = _wrap_pcm_as_wav(pcm, sample_rate=24000, channels=1)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert wav[12:16] == b"fmt "
    # Sample rate at offset 24 (little-endian uint32)
    assert struct.unpack_from("<I", wav, 24)[0] == 24000
    # Channels at offset 22 (little-endian uint16)
    assert struct.unpack_from("<H", wav, 22)[0] == 1
    # Data section follows
    assert wav[36:40] == b"data"
    # Data size
    assert struct.unpack_from("<I", wav, 40)[0] == len(pcm)


async def test_list_models_comes_from_live_catalog(provider):
    models = await provider.list_models()
    assert "google/gemini-3.8-flash-tts" in models
    assert "fish-audio/s3-pro" in models


async def test_added_dates_are_registered_from_catalog(provider):
    await provider.list_models()
    assert model_date("openrouter", "google/gemini-3.8-flash-tts") == {
        "day": "2026-09-23", "kind": "added"}
    assert model_date("openrouter", "hexgrad/kokoro-82m") is None      # no `created` field


async def test_expired_models_are_skipped(provider):
    models = await provider.list_models()
    assert "fish-audio/s1" not in models  # expiration_date in the past


def test_pcm_only_is_gemini():
    assert _is_pcm_only("google/gemini-3.8-flash-tts")
    assert not _is_pcm_only("sesame/csm-1b")


async def test_prices_are_registered_from_catalog(provider):
    await provider.list_models()
    assert estimate_cost_usd("openrouter", "deepgram/aura-2", 1000) == pytest.approx(0.03)
    # Gemini: text tokens priced per char + audio tokens estimated.
    assert estimate_cost_usd("openrouter", "google/gemini-3.8-flash-tts", 1000) > 0.01
    # Seed Audio: billed per second of audio ($0.15/min), ~65 s per 1 000 characters.
    assert estimate_cost_usd("openrouter", "bytedance-seed/seed-audio-1-5", 1000) == (
        pytest.approx(0.1625)
    )


@respx.mock
async def test_synthesize_mp3_passthrough(provider):
    route = respx.post("https://openrouter.ai/api/v1/audio/speech").mock(
        return_value=httpx.Response(200, content=b"MP3DATA", headers={"content-type": "audio/mpeg"})
    )
    audio, mime = await provider.synthesize("hi", "sesame/csm-1b", "nova")
    assert audio == b"MP3DATA"
    assert mime == "audio/mpeg"
    body = json.loads(route.calls.last.request.content)
    assert body["model"] == "sesame/csm-1b"
    assert body["response_format"] == "mp3"
    assert body["voice"] == "nova"


@respx.mock
async def test_synthesize_pcm_wrapped_as_wav(provider):
    pcm = b"\x10\x00" * 50
    respx.post("https://openrouter.ai/api/v1/audio/speech").mock(
        return_value=httpx.Response(
            200,
            content=pcm,
            headers={"content-type": "audio/pcm;rate=24000;channels=1"},
        )
    )
    audio, mime = await provider.synthesize(
        "salut", "google/gemini-3.8-flash-tts", "Kore", language="fr"
    )
    assert mime == "audio/wav"
    assert audio[:4] == b"RIFF"
    assert audio[8:12] == b"WAVE"
    # Header (44) + pcm payload (100) = 144 bytes
    assert len(audio) == 44 + len(pcm)


@respx.mock
async def test_gemini_forces_pcm_format(provider):
    route = respx.post("https://openrouter.ai/api/v1/audio/speech").mock(
        return_value=httpx.Response(
            200,
            content=b"\x00\x00",
            headers={"content-type": "audio/pcm;rate=24000;channels=1"},
        )
    )
    await provider.synthesize("x", "google/gemini-3.8-flash-tts", "Kore")
    body = json.loads(route.calls.last.request.content)
    assert body["response_format"] == "pcm"


@respx.mock
async def test_synthesize_http_error(provider):
    respx.post("https://openrouter.ai/api/v1/audio/speech").mock(
        return_value=httpx.Response(402, json={"error": {"message": "Insufficient credits"}})
    )
    with pytest.raises(httpx.HTTPStatusError):
        await provider.synthesize("x", "sesame/csm-1b", "nova")


async def test_list_voices_gemini_are_generalists(provider):
    voices = await provider.list_voices("google/gemini-3.8-flash-tts")
    assert [v.id for v in voices] == ["Zephyr", "Kore"]
    assert all(v.language is None for v in voices)


async def test_voice_languages_are_derived(provider):
    async def lang(model, vid):
        return next(v for v in await provider.list_voices(model) if v.id == vid).language

    assert await lang("mistralai/voxtral-mini-tts-2603", "fr_marie_neutral") == "fr"
    assert await lang("mistralai/voxtral-mini-tts-2603", "gb_jane_sad") == "en"
    assert await lang("mistralai/voxtral-mini-tts-3-1", "fr_marie_happy") == "fr"
    assert await lang("mistralai/voxtral-mini-tts-3-1", "voice_3150") is None
    qwen = "qwen/qwen-audio-3.1-tts-flash"
    assert await lang(qwen, "qwen-audio-3.1-tts-flash-aube_fr") == "fr"
    assert await lang(qwen, "qwen-audio-3.1-tts-flash-brisa_es_mx") == "es"
    assert await lang(qwen, "Emily_v3.1") is None
    assert await lang("hexgrad/kokoro-82m", "ff_siwis") == "fr"
    assert await lang("hexgrad/kokoro-82m", "jf_alpha") == "ja"
    assert await lang("canopylabs/orpheus-3b-0.1-ft", "tara") == "en"
    assert await lang("minimax/speech-2.8-hd", "English_radiant_girl") == "en"
    assert await lang("bytedance-seed/seed-audio-1-5", "Tim") is None


async def test_every_model_has_at_least_one_voice(provider):
    # The catalogue hides models without voices, so each model must expose ≥ 1.
    for m in await provider.list_models():
        assert await provider.list_voices(m), m


async def test_list_voices_deepgram_language_from_suffix(provider):
    voices = await provider.list_voices("deepgram/aura-2")
    agathe = next(v for v in voices if v.id == "aura-2-agathe-fr")
    assert (agathe.name, agathe.language) == ("Agathe", "fr")


async def test_list_voices_mai_language_from_locale(provider):
    voices = await provider.list_voices("microsoft/mai-voice-2.1")
    soleil = next(v for v in voices if v.id == "fr-FR-Soleil:MAI-Voice-2.1")
    assert (soleil.name, soleil.language) == ("Soleil", "fr")


async def test_default_voice_is_omitted_from_request(provider, router):
    # Fish Audio has no named voices → single "Default" voice with empty id.
    assert [v.id for v in await provider.list_voices("fish-audio/s3-pro")] == [""]
    route = router.post("https://openrouter.ai/api/v1/audio/speech").mock(
        return_value=httpx.Response(200, content=b"MP3", headers={"content-type": "audio/mpeg"})
    )
    await provider.synthesize("hi", "fish-audio/s3-pro", "")
    assert "voice" not in json.loads(route.calls.last.request.content)


def test_provider_voices_depend_on_model(provider):
    assert provider.voices_depend_on_model is True


async def test_mp3_rejected_retries_in_pcm_and_remembers(provider, router):
    calls = []

    def reply(request):
        fmt = json.loads(request.content)["response_format"]
        calls.append(fmt)
        if fmt == "mp3":
            return httpx.Response(
                400, json={"error": {"message": 'response_format "mp3" is not supported '
                                                "by this provider. Supported: pcm."}}
            )
        return httpx.Response(200, content=b"\x00\x00",
                              headers={"content-type": "audio/pcm;rate=24000;channels=1"})

    router.post("https://openrouter.ai/api/v1/audio/speech").mock(side_effect=reply)
    audio, mime = await provider.synthesize("hi", "heygen/heygen-voice-1", "nadine")
    assert mime == "audio/wav" and calls == ["mp3", "pcm"]
    await provider.synthesize("hi", "heygen/heygen-voice-1", "nadine")
    assert calls == ["mp3", "pcm", "pcm"]  # learned: no second mp3 attempt


async def test_technical_voice_ids_get_readable_names(provider):
    aube = (await provider.list_voices("qwen/qwen-audio-3.1-tts-flash"))[1]
    assert aube.name == "Aube"
    myra = (await provider.list_voices("bytedance-seed/seed-tts-3-0"))[0]
    assert (myra.name, myra.gender, myra.language) == ("Myra cmb", "female", None)
