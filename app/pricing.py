"""Estimated TTS costs per provider/model.

Prices are USD per 1 000 characters of input text. They're approximations:
- OpenAI tts-1/tts-1-hd are billed per character (exact).
- OpenAI gpt-4o-mini-tts is billed per audio token (rough char-based estimate).
- OpenRouter and ElevenLabs rates are NOT listed here: their providers read them live from
  the provider's model catalogue and register them with `set_rate()` (see each provider).
- Cartesia bills 1 credit per character: rate of the Pro plan ($5 for 100K credits).

Rates below were checked on 2026-12-26 on each vendor's pricing page (Azure: Retail Prices API).

This is a comparison tool — relative numbers matter more than absolute precision.
"""
from __future__ import annotations

# USD per 1000 characters of input text.
_PRICE_PER_1K_CHARS: dict[tuple[str, str], float] = {
    # --- OpenAI ---
    ("openai", "gpt-4o-mini-tts"): 0.015,   # ~$0.015/min of audio (OpenAI estimate)
    ("openai", "tts-1"):           0.015,   # $15/1M chars
    ("openai", "tts-1-hd"):        0.030,   # $30/1M chars

    # --- Cartesia ---
    ("cartesia", "sonic-3.6"): 0.050,
    ("cartesia", "sonic-3.5"): 0.050,
    ("cartesia", "sonic-3"):   0.050,

    # --- Murf (pay as you go) ---
    ("murf", "GEN3"):       0.030,
    ("murf", "falcon-2.1"): 0.010,

    # --- Azure Speech (S0; F0 tier = 0.5M chars free/month) ---
    ("azure", "neural-standard"):     0.015,
    ("azure", "neural-multilingual"): 0.015,  # same meter as standard neural voices
    ("azure", "neural-hd"):           0.022,  # Dragon HD and HD Omni
    ("azure", "neural-hd-flash"):     0.015,  # billed like standard neural voices
    ("azure", "mai-voice"):           0.022,  # Microsoft's rate as listed on OpenRouter
    ("azure", "mai-voice-flash"):     0.015,  # idem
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
