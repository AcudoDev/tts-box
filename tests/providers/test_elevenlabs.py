import json

import httpx
import pytest
import respx

from app.pricing import estimate_cost_usd
from app.providers.elevenlabs import ElevenLabsProvider


@pytest.fixture
def provider():
    return ElevenLabsProvider(api_key="test-key")


@respx.mock
async def test_synthesize_posts_correctly(provider):
    route = respx.post(
        "https://api.elevenlabs.io/v1/text-to-speech/voice123"
    ).mock(return_value=httpx.Response(200, content=b"MP3DATA", headers={"content-type": "audio/mpeg"}))

    audio, mime = await provider.synthesize("hello", "eleven_multilingual_v2", "voice123")

    assert audio == b"MP3DATA"
    assert mime == "audio/mpeg"
    req = route.calls.last.request
    assert req.headers["xi-api-key"] == "test-key"
    body = json.loads(req.content)
    assert body == {"text": "hello", "model_id": "eleven_multilingual_v2"}


@respx.mock
async def test_synthesize_raises_on_http_error(provider):
    respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(401, json={"detail": "unauthorized"})
    )
    with pytest.raises(httpx.HTTPStatusError):
        await provider.synthesize("hi", "eleven_multilingual_v2", "v")


@respx.mock
async def test_list_voices_parses_response(provider):
    respx.get("https://api.elevenlabs.io/v1/voices").mock(
        return_value=httpx.Response(200, json={
            "voices": [
                {"voice_id": "v1", "name": "Rachel", "labels": {"language": "en", "gender": "female"}},
                {"voice_id": "v2", "name": "Bob", "labels": {}},
            ]
        })
    )
    voices = await provider.list_voices("eleven_multilingual_v2")
    assert len(voices) == 2
    assert voices[0].id == "v1"
    assert voices[0].name == "Rachel"
    assert voices[0].language == "en"
    assert voices[1].language is None


@respx.mock
async def test_list_models_reads_live_tts_models_and_prices(provider):
    respx.get("https://api.elevenlabs.io/v1/models").mock(
        return_value=httpx.Response(200, json=[
            {"model_id": "eleven_v4", "can_do_text_to_speech": True,
             "model_rates": {"character_cost_multiplier": 1.0}},
            {"model_id": "eleven_flash_v2_5", "can_do_text_to_speech": True,
             "model_rates": {"character_cost_multiplier": 0.5}},
            {"model_id": "eleven_english_sts_v2", "can_do_text_to_speech": False},
        ])
    )
    assert await provider.list_models() == ["eleven_v4", "eleven_flash_v2_5"]
    assert estimate_cost_usd("elevenlabs", "eleven_v4", 1000) == pytest.approx(0.22)
    assert estimate_cost_usd("elevenlabs", "eleven_flash_v2_5", 1000) == pytest.approx(0.11)
    # Cached: a second call doesn't hit the API again.
    await provider.list_models()
    assert respx.calls.call_count == 1


@respx.mock
async def test_synthesize_passes_language_code(provider):
    respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(200, content=b"x", headers={"content-type": "audio/mpeg"})
    )
    await provider.synthesize("salut", "eleven_v3", "v", language="fr")
    body = json.loads(respx.calls.last.request.content)
    assert body["language_code"] == "fr"


@respx.mock
async def test_synthesize_omits_language_when_none(provider):
    respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(200, content=b"x", headers={"content-type": "audio/mpeg"})
    )
    await provider.synthesize("hi", "eleven_v3", "v")
    body = json.loads(respx.calls.last.request.content)
    assert "language_code" not in body
