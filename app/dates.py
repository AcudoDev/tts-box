"""When each model came out, to sort the newest first.

Two kinds of date, never mixed up on the page:
- "released": the vendor's own release date, listed below with its source;
- "added": the date a model joined a live catalogue (OpenRouter's `created` field), which
  the provider registers with `set_added()`. An old model can have been added recently.

A model without a published date has none: it is shown as unknown and sorted last.
Checked on 2026-12-26.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

_RELEASED: dict[tuple[str, str], date] = {
    # openai.com/index/introducing-our-next-generation-audio-models
    ("openai", "gpt-4o-mini-tts"): date(2025, 3, 20),
    # openai.com/index/new-models-and-developer-products-announced-at-devday
    ("openai", "tts-1"):    date(2023, 11, 6),
    ("openai", "tts-1-hd"): date(2023, 11, 6),
    # docs.cartesia.ai/changelog (sonic-3 has had later snapshots; this is its launch)
    ("cartesia", "sonic-3.6"): date(2026, 8, 27),
    ("cartesia", "sonic-3.5"): date(2026, 5, 4),
    ("cartesia", "sonic-3"):   date(2025, 10, 27),
    # murf.ai/api/docs/changelog (no launch date published for GEN3)
    ("murf", "falcon-2.1"): date(2026, 10, 19),
    # Azure: our models are families of voices that keep growing, so no single date.
}

_ADDED: dict[tuple[str, str], date] = {}


def set_added(provider: str, model: str, timestamp: float | None) -> None:
    """Register the Unix time at which a live catalogue added a model (None = unknown)."""
    if timestamp:
        _ADDED[(provider, model)] = datetime.fromtimestamp(timestamp, UTC).date()
    else:
        _ADDED.pop((provider, model), None)


def model_date(provider: str, model: str) -> dict[str, str] | None:
    """`{"day": "2026-08-27", "kind": "released" | "added"}`, or None if unknown."""
    key = (provider, model)
    for kind, days in (("released", _RELEASED), ("added", _ADDED)):
        if day := days.get(key):
            return {"day": day.isoformat(), "kind": kind}
    return None
