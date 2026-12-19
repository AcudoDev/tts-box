"""Estimated TTS costs per provider/model.

Prices are USD per 1 000 characters of input text. They're approximations:
- OpenAI tts-1/tts-1-hd are billed per character (exact).
- OpenAI gpt-4o-mini-tts is billed per audio token (rough char-based estimate).
- OpenRouter and ElevenLabs rates are NOT listed here: their providers read them live from
  the provider's model catalogue and register them with `set_rate()` (see each provider).
- Cartesia Sonic 3.x: no public per-character rate found (2026-12-18) → unpriced.

This is a comparison tool — relative numbers matter more than absolute precision.
"""
from __future__ import annotations

# USD per 1000 characters of input text.
_PRICE_PER_1K_CHARS: dict[tuple[str, str], float] = {
    # --- OpenAI ---
    ("openai", "gpt-4o-mini-tts"): 0.015,   # ~$0.015/min of audio (OpenAI estimate)
    ("openai", "tts-1"):           0.015,   # $15/1M chars
    ("openai", "tts-1-hd"):        0.030,   # $30/1M chars

    # --- Murf (Creator plan, ~$0.20/1k chars on subscription; Gen2 rate, Gen3 not published) ---
    ("murf", "GEN3"): 0.200,

    # --- Azure Speech (Neural Standard $16/1M chars on S0; F0 tier = 0.5M chars free/month) ---
    ("azure", "neural-standard"):     0.016,
    ("azure", "neural-hd"):           0.030,  # Dragon HD voices, premium tier
    ("azure", "neural-multilingual"): 0.024,  # multilingual voices, slight premium
}


# Rates discovered at runtime (live catalogues). They take precedence over the table above.
_LIVE_RATES: dict[tuple[str, str], float | None] = {}


def set_rate(provider: str, model: str, usd_per_1k_chars: float | None) -> None:
    """Register a rate read from a provider's live catalogue (None = unknown)."""
    _LIVE_RATES[(provider, model)] = usd_per_1k_chars


def estimate_cost_usd(provider: str, model: str, char_count: int) -> float | None:
    """Return estimated cost in USD for synthesizing `char_count` characters.

    Returns None if pricing is unknown for the given provider/model.
    """
    key = (provider, model)
    rate = _LIVE_RATES[key] if key in _LIVE_RATES else _PRICE_PER_1K_CHARS.get(key)
    if rate is None:
        return None
    return char_count / 1000.0 * rate
