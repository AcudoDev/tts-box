from app.pricing import estimate_cost_usd, set_rate


def test_known_provider_model_returns_cost():
    cost = estimate_cost_usd("openai", "tts-1", 1000)
    assert cost == 0.015


def test_proportional_to_char_count():
    base = estimate_cost_usd("openai", "tts-1", 1000)
    doubled = estimate_cost_usd("openai", "tts-1", 2000)
    assert doubled == 2 * base


def test_unknown_provider_returns_none():
    assert estimate_cost_usd("unknown", "any", 100) is None


def test_unknown_model_returns_none():
    assert estimate_cost_usd("openai", "fake-model-xyz", 100) is None


def test_zero_chars_zero_cost():
    assert estimate_cost_usd("openai", "tts-1", 0) == 0.0


def test_live_rate_overrides_and_can_be_unknown():
    set_rate("test-prov", "m", 0.5)
    assert estimate_cost_usd("test-prov", "m", 2000) == 1.0
    set_rate("test-prov", "m", None)
    assert estimate_cost_usd("test-prov", "m", 2000) is None


async def test_every_fixed_model_has_a_price(monkeypatch):
    from datetime import date

    from app.providers.azure import AzureSpeechProvider
    from app.providers.cartesia import CartesiaProvider
    from app.providers.murf import MurfProvider
    from app.providers.openai import OpenAIProvider

    monkeypatch.setattr("app.providers.openai._SHUTDOWN", date.max)
    for cls in (AzureSpeechProvider, CartesiaProvider, MurfProvider, OpenAIProvider):
        for model in await cls(api_key="k").list_models():
            assert estimate_cost_usd(cls.name, model, 1000), (cls.name, model)
