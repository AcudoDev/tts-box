import pytest

from app.labels import editor_name, model_name


@pytest.mark.parametrize("model, expected", [
    ("google/gemini-3.8-flash-tts", "Gemini 3.8 Flash TTS"),
    ("mistralai/voxtral-mini-tts-3-0", "Voxtral Mini TTS 3.0"),
    ("mistralai/voxtral-mini-tts-2603", "Voxtral Mini TTS 2603"),
    ("fish-audio/s2.1-pro-free:free", "S2.1 Pro (gratuit)"),
    ("microsoft/mai-voice-2-flash", "MAI Voice 2 Flash"),
    ("GEN3", "Gen3"),
    ("eleven_multilingual_v2", "Eleven Multilingual V2"),
])
def test_model_name(model, expected):
    assert model_name(model) == expected


def test_editor_name():
    assert editor_name("openrouter", "x-ai/grok-voice-tts-1.0") == "xAI"
    assert editor_name("openrouter", "new-vendor/some-tts") == "New Vendor"   # unknown vendor
    assert editor_name("azure", "neural-hd") == "Azure Speech"
