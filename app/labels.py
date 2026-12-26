"""Readable names for models and their editors (display only, never sent to an API)."""
from __future__ import annotations

import re

PROVIDER_LABELS = {
    "elevenlabs": "ElevenLabs",
    "openai":     "OpenAI",
    "cartesia":   "Cartesia",
    "murf":       "Murf",
    "azure":      "Azure Speech",
    "openrouter": "OpenRouter",
}

# OpenRouter vendor slug → editor. Unknown slugs are title-cased, so a new vendor still
# reads fine without touching this table.
_EDITORS = {
    "assemblyai": "AssemblyAI", "bytedance-seed": "ByteDance", "canopylabs": "Canopy Labs",
    "elevenlabs": "ElevenLabs", "heygen": "HeyGen", "minimax": "MiniMax",
    "mistralai": "Mistral", "openai": "OpenAI", "resembleai": "Resemble AI",
    "stepfun": "StepFun", "x-ai": "xAI",
}
_WORDS = {
    "tts": "TTS", "hd": "HD", "mai": "MAI", "csm": "CSM", "gpt": "GPT", "ft": "FT",
    "assemblyai": "AssemblyAI", "heygen": "HeyGen", "stepaudio": "StepAudio",
    "gen3": "Gen3", "82m": "82M", "1b": "1B", "1.7b": "1.7B", "3b": "3B",
}


def editor_name(provider: str, model: str) -> str:
    """'openrouter', 'x-ai/grok-voice' → 'xAI'; a direct provider is its own editor."""
    if provider == "openrouter" and "/" in model:
        slug = model.split("/", 1)[0]
        return _EDITORS.get(slug, slug.replace("-", " ").title())
    return PROVIDER_LABELS.get(provider, provider)


def model_name(model: str) -> str:
    """'google/gemini-3.8-flash-tts' → 'Gemini 3.8 Flash TTS'."""
    tail = model.split("/", 1)[-1]
    tail, _, variant = tail.partition(":")
    if variant:
        tail = tail.removesuffix(f"-{variant}")
    tail = re.sub(r"(?<![\d.])(\d)-(\d)(?!\d)", r"\1.\2", tail)   # "tts-3-0" → "tts-3.0"
    words = [w for w in re.split(r"[-_ ]+", tail) if w]
    name = " ".join(_WORDS.get(w.lower(), w[:1].upper() + w[1:]) for w in words)
    return f"{name} ({'gratuit' if variant == 'free' else variant})" if variant else name
