from __future__ import annotations

import asyncio
import hashlib
import sys
import time
from dataclasses import dataclass

from app.providers.base import TTSProvider, Voice


@dataclass(frozen=True)
class Selection:
    id: str            # option_id
    label: str         # nom de voix affiché
    provider: str
    model: str
    voice: str
    language: str | None


def option_id(provider: str, model: str, voice: str) -> str:
    return hashlib.sha1(f"{provider}|{model}|{voice}".encode()).hexdigest()[:12]


def voice_matches_language(voice: Voice, lang: str) -> bool:
    """A voice with a declared language appears only under that language; a voice with
    no language (OpenAI, Gemini, gpt-4o-mini…) is a generalist shown under every language.

    The model's multilingual *capability* no longer widens a language-specific voice
    (e.g. Voxtral 'Marie (French)') to other languages — the declared language governs.
    """
    return voice.language is None or voice.language == lang


_TTL_SECONDS = 3600.0
# clé (provider_name, model) → (timestamp, list[Voice])
_cache: dict[tuple[str, str], tuple[float, list[Voice]]] = {}
# Why a provider's catalogue could not be read, so the page can say it instead of
# silently hiding the provider. Cleared as soon as the provider answers again.
errors: dict[str, Exception] = {}
_fetching = asyncio.Lock()


async def _voices_for(name: str, provider: TTSProvider, model: str, *, refresh: bool) -> list[Voice]:
    key = (name, model)
    if not refresh:
        hit = _cache.get(key)
        if hit and (time.monotonic() - hit[0]) < _TTL_SECONDS:
            return hit[1]
    voices = await provider.list_voices(model)
    _cache[key] = (time.monotonic(), voices)
    return voices


async def fetch_all(
    providers: dict[str, TTSProvider], *, refresh: bool = False
) -> dict[str, dict[str, list[Voice]]]:
    """{provider_name: {model: [Voice]}} — parallélisé, caché (TTL 1 h)."""
    async with _fetching:      # a page load asks twice at once: the second call reads the cache
        return await _fetch_all(providers, refresh=refresh)


async def _fetch_all(
    providers: dict[str, TTSProvider], *, refresh: bool
) -> dict[str, dict[str, list[Voice]]]:
    async def _one(name: str, provider: TTSProvider) -> tuple[str, dict[str, list[Voice]]]:
        errors.pop(name, None)
        try:
            models = await provider.list_models(refresh=refresh)
            if not provider.voices_depend_on_model and models:
                # Same list for every model: fetch/cache it once, under models[0].
                shared = await _voices_for(name, provider, models[0], refresh=refresh)
                return name, dict.fromkeys(models, shared)
            results = await asyncio.gather(
                *(_voices_for(name, provider, m, refresh=refresh) for m in models)
            )
            return name, dict(zip(models, results))
        except Exception as e:
            errors[name] = e
            # A broken provider (bad key, rate-limit, network outage) must not break
            # the whole catalog — skip it and let the healthy providers render.
            print(f"[voice_catalog] listing voices for '{name}' failed: {e}", file=sys.stderr)
            return name, {}

    pairs = await asyncio.gather(*(_one(n, p) for n, p in providers.items()))
    return _without_duplicates(dict(pairs))


def _without_duplicates(
    fetched: dict[str, dict[str, list[Voice]]],
) -> dict[str, dict[str, list[Voice]]]:
    """Drop OpenRouter models whose vendor is already served by its direct integration.

    The direct one exposes the account's own voices, so it wins. If it has no key or is
    failing, OpenRouter's copy stays: "elevenlabs/eleven-v4" remains testable.
    """
    if "openrouter" in fetched:
        fetched["openrouter"] = {
            model: voices for model, voices in fetched["openrouter"].items()
            if not fetched.get(model.split("/", 1)[0])
        }
    return fetched


# Single source of truth: ISO 639-1 code → (English name, representative ISO 3166-1
# country for the flag, or None). Covers every code our providers report (incl. a few
# Azure non-standard truncations like "wu"/"yu"). The flag's country is *representative*
# of the language, not authoritative (e.g. "en" → GB, "pt" → PT, "ar" → SA).
_LANGUAGES: dict[str, tuple[str, str | None]] = {
    "af": ("Afrikaans", "ZA"), "am": ("Amharic", "ET"), "ar": ("Arabic", "SA"),
    "as": ("Assamese", "IN"), "az": ("Azerbaijani", "AZ"), "ba": ("Bashkir", "RU"),
    "be": ("Belarusian", "BY"), "bg": ("Bulgarian", "BG"), "bn": ("Bengali", "BD"),
    "bo": ("Tibetan", "CN"), "bs": ("Bosnian", "BA"), "ca": ("Catalan", "ES"),
    "ceb": ("Cebuano", "PH"), "crs": ("Seychellois Creole", "SC"), "la": ("Latin", None),
    "cs": ("Czech", "CZ"), "cy": ("Welsh", "GB"), "da": ("Danish", "DK"),
    "de": ("German", "DE"), "dv": ("Divehi", "MV"), "el": ("Greek", "GR"),
    "en": ("English", "GB"), "eo": ("Esperanto", None), "es": ("Spanish", "ES"),
    "et": ("Estonian", "EE"), "eu": ("Basque", "ES"), "fa": ("Persian", "IR"),
    "fi": ("Finnish", "FI"), "fil": ("Filipino", "PH"), "fo": ("Faroese", "FO"),
    "fr": ("French", "FR"), "ga": ("Irish", "IE"), "gl": ("Galician", "ES"),
    "gu": ("Gujarati", "IN"), "ha": ("Hausa", "NG"), "he": ("Hebrew", "IL"),
    "hi": ("Hindi", "IN"), "hr": ("Croatian", "HR"), "hu": ("Hungarian", "HU"),
    "hy": ("Armenian", "AM"), "id": ("Indonesian", "ID"), "is": ("Icelandic", "IS"),
    "it": ("Italian", "IT"), "iu": ("Inuktitut", "CA"), "ja": ("Japanese", "JP"),
    "jv": ("Javanese", "ID"), "ka": ("Georgian", "GE"), "kk": ("Kazakh", "KZ"),
    "km": ("Khmer", "KH"), "kn": ("Kannada", "IN"), "ko": ("Korean", "KR"),
    "ku": ("Kurdish", "TR"), "ky": ("Kyrgyz", "KG"), "lb": ("Luxembourgish", "LU"),
    "lo": ("Lao", "LA"), "lt": ("Lithuanian", "LT"), "lv": ("Latvian", "LV"),
    "mk": ("Macedonian", "MK"), "ml": ("Malayalam", "IN"), "mn": ("Mongolian", "MN"),
    "mr": ("Marathi", "IN"), "ms": ("Malay", "MY"), "mt": ("Maltese", "MT"),
    "my": ("Burmese", "MM"), "nb": ("Norwegian Bokmål", "NO"), "ne": ("Nepali", "NP"),
    "nl": ("Dutch", "NL"), "nn": ("Norwegian Nynorsk", "NO"), "no": ("Norwegian", "NO"),
    "or": ("Odia", "IN"), "pa": ("Punjabi", "IN"), "pl": ("Polish", "PL"),
    "ps": ("Pashto", "AF"), "pt": ("Portuguese", "PT"), "ro": ("Romanian", "RO"),
    "ru": ("Russian", "RU"), "sd": ("Sindhi", "PK"), "si": ("Sinhala", "LK"),
    "sk": ("Slovak", "SK"), "sl": ("Slovenian", "SI"), "so": ("Somali", "SO"),
    "sq": ("Albanian", "AL"), "sr": ("Serbian", "RS"), "su": ("Sundanese", "ID"),
    "sv": ("Swedish", "SE"), "sw": ("Swahili", "TZ"), "ta": ("Tamil", "IN"),
    "te": ("Telugu", "IN"), "tg": ("Tajik", "TJ"), "th": ("Thai", "TH"),
    "ti": ("Tigrinya", "ER"), "tk": ("Turkmen", "TM"), "tl": ("Filipino", "PH"),
    "tr": ("Turkish", "TR"), "tt": ("Tatar", "RU"), "uk": ("Ukrainian", "UA"),
    "ur": ("Urdu", "PK"), "uz": ("Uzbek", "UZ"), "vi": ("Vietnamese", "VN"),
    "wu": ("Wu Chinese", "CN"), "xh": ("Xhosa", "ZA"), "yu": ("Cantonese", "HK"),
    "zh": ("Chinese", "CN"), "zu": ("Zulu", "ZA"),
}

# Common languages ALWAYS offered in the selector, even if only multilingual voices
# (which can speak them) are configured. Kept deliberately separate from _LANGUAGES:
# that map is a lookup table, not the "always show these" set.
_CURATED = {"en", "fr", "es", "de", "it", "pt", "nl", "pl", "ru", "tr", "ar", "hi", "zh", "ja", "ko"}


def language_name(code: str) -> str:
    """English display name; unknown codes fall back to the upper-cased code."""
    return _LANGUAGES.get(code, (code.upper(),))[0]


def flag_country(language: str | None) -> str | None:
    """Lowercase ISO 3166-1 country code for a language's flag (consumed by the
    flag-icons CSS class `fi-XX`). None when there's no representative country."""
    country = _LANGUAGES.get(language or "", (None, None))[1]
    return country.lower() if country else None


def available_languages(fetched: dict[str, dict[str, list[Voice]]]) -> list[str]:
    langs: set[str] = set(_CURATED)
    for by_model in fetched.values():
        for voices in by_model.values():
            for v in voices:
                if v.language:
                    langs.add(v.language)
    return sorted(langs)


def groups_for_language(
    fetched: dict[str, dict[str, list[Voice]]],
    provider_order: dict[str, str],
    lang: str,
) -> list[tuple[str, list[tuple[str, list[Voice]]]]]:
    """[(provider, [(model, [Voice filtrées])])] — modèles/providers vides omis."""
    out: list[tuple[str, list[tuple[str, list[Voice]]]]] = []
    ordered = [p for p in provider_order if p in fetched] + [
        p for p in fetched if p not in provider_order
    ]
    for prov in ordered:
        models: list[tuple[str, list[Voice]]] = []
        for model, voices in fetched[prov].items():
            kept = [v for v in voices if voice_matches_language(v, lang)]
            if kept:
                models.append((model, kept))
        if models:
            out.append((prov, models))
    return out


def resolve_voice(
    fetched: dict[str, dict[str, list[Voice]]], provider: str, model: str, voice_id: str
) -> Voice | None:
    for v in fetched.get(provider, {}).get(model, []):
        if v.id == voice_id:
            return v
    return None
