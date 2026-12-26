import base64
import json

import httpx
import pytest
import respx

from app.providers.murf import MurfProvider


@pytest.fixture
def provider():
    return MurfProvider(api_key="mk-test")


async def test_list_models(provider):
    assert await provider.list_models() == ["GEN3", "falcon-2.1"]


@respx.mock
async def test_falcon_streams_raw_audio(provider):
    route = respx.post("https://global.api.murf.ai/v1/speech/stream").mock(
        return_value=httpx.Response(200, content=b"MP3DATA")
    )
    audio, mime = await provider.synthesize("salut", "falcon-2.1", "fr-FR-axel", language="fr")
    assert (audio, mime) == (b"MP3DATA", "audio/mpeg")
    body = json.loads(route.calls.last.request.content)
    assert body == {"text": "salut", "voiceId": "fr-FR-axel", "format": "MP3",
                    "model": "falcon-2.1", "locale": "fr-FR"}


@pytest.mark.parametrize("model,param", [("GEN3", "gen3"), ("falcon-2.1", "falcon-2.1")])
@respx.mock
async def test_list_voices_filters_by_model(provider, model, param):
    route = respx.get("https://api.murf.ai/v1/speech/voices").mock(
        return_value=httpx.Response(200, json=[])
    )
    await provider.list_voices(model)
    assert route.calls.last.request.url.params["model"] == param


@respx.mock
async def test_synthesize_decodes_base64_audio(provider):
    raw = b"FAKEMP3BYTES"
    encoded = base64.b64encode(raw).decode()
    route = respx.post("https://api.murf.ai/v1/speech/generate").mock(
        return_value=httpx.Response(200, json={"encodedAudio": encoded, "audioLengthInSeconds": 1.2})
    )
    audio, mime = await provider.synthesize("salut", "GEN3", "fr-FR-axel", language="fr")
    assert audio == raw
    assert mime == "audio/mpeg"

    req = route.calls.last.request
    assert req.headers["api-key"] == "mk-test"
    body = json.loads(req.content)
    assert body["text"] == "salut"
    assert body["voiceId"] == "fr-FR-axel"
    assert body["modelVersion"] == "GEN3"
    assert body["format"] == "MP3"
    assert body["encodeAsBase64"] is True
    assert body["locale"] == "fr-FR"


@pytest.mark.parametrize("voice_id,language,locale", [
    ("Natalie", "fr", "fr-FR"),   # no prefix → language hint
    ("Natalie", "xx", None),      # unknown language → omitted
    ("Natalie", None, None),
])
@respx.mock
async def test_synthesize_locale_fallback(provider, voice_id, language, locale):
    route = respx.post("https://api.murf.ai/v1/speech/generate").mock(
        return_value=httpx.Response(200, json={"encodedAudio": base64.b64encode(b"x").decode()})
    )
    await provider.synthesize("hi", "GEN3", voice_id, language=language)
    assert json.loads(route.calls.last.request.content).get("locale") == locale


@respx.mock
async def test_synthesize_missing_audio_raises(provider):
    respx.post("https://api.murf.ai/v1/speech/generate").mock(
        return_value=httpx.Response(200, json={"audioFile": "https://cdn.murf.ai/abc.mp3"})
    )
    with pytest.raises(RuntimeError, match="encodedAudio"):
        await provider.synthesize("hi", "GEN3", "en-US-natalie")


@respx.mock
async def test_synthesize_http_error(provider):
    respx.post("https://api.murf.ai/v1/speech/generate").mock(
        return_value=httpx.Response(401, json={"error": "invalid key"})
    )
    with pytest.raises(httpx.HTTPStatusError):
        await provider.synthesize("hi", "GEN3", "Natalie")


@respx.mock
async def test_list_voices_parses_locale_to_language(provider):
    respx.get("https://api.murf.ai/v1/speech/voices").mock(
        return_value=httpx.Response(200, json=[
            {"voiceId": "fr-FR-axel", "displayName": "Axel", "locale": "fr-FR", "gender": "Male"},
            {"voiceId": "en-US-natalie", "displayName": "Natalie", "locale": "en-US", "gender": "Female"},
        ])
    )
    voices = await provider.list_voices("GEN3")
    assert len(voices) == 2
    axel = next(v for v in voices if v.id == "fr-FR-axel")
    assert axel.name == "Axel"
    assert axel.language == "fr"
    assert axel.gender == "male"
    req = respx.calls.last.request
    assert req.headers["api-key"] == "mk-test"
