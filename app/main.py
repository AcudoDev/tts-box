from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Annotated

import truststore
from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import voice_catalog
from app.registry import load_providers
from app.synthesizer import Synthesizer
from app.voice_catalog import Selection, option_id

# Verify HTTPS against the OS trust store instead of certifi's bundle, so the app works
# behind antivirus or corporate TLS inspection (e.g. Kaspersky) whose root CA is only
# installed in the system store. Runs before any HTTPS request (clients are per call).
truststore.inject_into_ssl()
load_dotenv()

ROOT = Path(__file__).resolve().parent

app = FastAPI()
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "templates")
templates.env.filters["flag_country"] = voice_catalog.flag_country
# Cache-buster: a stale cached stylesheet would pair old CSS with new markup.
templates.env.globals["css_version"] = int((ROOT / "static" / "style.css").stat().st_mtime)


PROVIDERS = load_providers()
SYNTH = Synthesizer(on_done=lambda *a: _save_clip(*a))

DEFAULT_LANG = "en"

# Sample text per language (ISO 639-1 key, fallback = EN).
# Each sentence exercises prosody, rhythm and naturalness — useful for TTS comparison.
SAMPLE_TEXT: dict[str, str] = {
    "en": "Hello, this is a test sentence to compare several text-to-speech voices. "
          "Listen to the prosody, rhythm and overall quality across providers.",
    "fr": "Bonjour, voici un texte de test pour comparer plusieurs voix de synthèse vocale. "
          "Évaluez la prosodie, le rythme et la qualité entre les fournisseurs.",
    "es": "Hola, esta es una frase de prueba para comparar varias voces de síntesis de voz. "
          "Escucha la prosodia, el ritmo y la calidad general de los proveedores.",
    "de": "Hallo, dies ist ein Testsatz zum Vergleich mehrerer Sprachausgabe-Stimmen. "
          "Achten Sie auf Prosodie, Rhythmus und Klangqualität.",
    "it": "Ciao, questa è una frase di prova per confrontare diverse voci di sintesi vocale. "
          "Ascolta la prosodia, il ritmo e la qualità complessiva.",
    "pt": "Olá, esta é uma frase de teste para comparar várias vozes de texto para fala. "
          "Ouça a prosódia, o ritmo e a qualidade geral entre os provedores.",
    "nl": "Hallo, dit is een testzin om meerdere tekst-naar-spraak-stemmen te vergelijken. "
          "Let op de prosodie, het ritme en de algehele kwaliteit.",
    "pl": "Cześć, to jest zdanie testowe do porównania kilku głosów syntezy mowy. "
          "Zwróć uwagę na prozodię, rytm i ogólną jakość.",
    "ru": "Привет, это тестовое предложение для сравнения нескольких голосов синтеза речи. "
          "Обратите внимание на просодию, ритм и общее качество.",
    "tr": "Merhaba, bu, çeşitli metinden konuşmaya seslerini karşılaştırmak için bir test cümlesidir. "
          "Prozodi, ritim ve genel kaliteye dikkat edin.",
    "ar": "مرحباً، هذه جملة اختبارية لمقارنة عدة أصوات تحويل النص إلى كلام. "
          "استمع إلى النبر والإيقاع والجودة العامة عبر مزودي الخدمة.",
    "hi": "नमस्ते, यह टेक्स्ट-टू-स्पीच आवाज़ों की तुलना के लिए एक परीक्षण वाक्य है। "
          "स्वर, लय और समग्र गुणवत्ता पर ध्यान दें।",
    "zh": "你好，这是一个用于比较多种文本转语音声音的测试句子。请留意语调、节奏和整体质量。",
    "ja": "こんにちは、これは複数の音声合成の声を比較するためのテスト文です。"
          "韻律、リズム、そして全体的な品質に注目してください。",
    "ko": "안녕하세요, 여러 텍스트 음성 변환 목소리를 비교하기 위한 테스트 문장입니다. "
          "억양, 리듬, 그리고 전반적인 품질에 주목하세요.",
    "sv": "Hej, det här är en testmening för att jämföra flera text-till-tal-röster. "
          "Lyssna på prosodi, rytm och övergripande kvalitet.",
    "da": "Hej, dette er en testsætning til at sammenligne flere tekst-til-tale-stemmer. "
          "Lyt til prosodi, rytme og den overordnede kvalitet.",
    "nb": "Hei, dette er en testsetning for å sammenligne flere tekst-til-tale-stemmer. "
          "Lytt til prosodi, rytme og generell kvalitet.",
    "fi": "Hei, tämä on testilause useiden teksti puheeksi -äänten vertailuun. "
          "Kuuntele prosodiaa, rytmiä ja yleistä laatua.",
    "uk": "Привіт, це тестове речення для порівняння декількох голосів синтезу мовлення. "
          "Зверніть увагу на просодію, ритм та загальну якість.",
}


# Provider display labels. Accent colors live in style.css as --p-* tokens keyed
# on [data-provider] (see "Provider accent tokens").
PROVIDER_LABELS = {
    "elevenlabs": "ElevenLabs",
    "openai":     "OpenAI",
    "cartesia":   "Cartesia",
    "murf":       "Murf",
    "azure":      "Azure Speech",
    "openrouter": "OpenRouter",
}


_MIME_TO_EXT = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/ogg": "ogg",
}


def _ext_for(mime: str | None) -> str:
    return _MIME_TO_EXT.get((mime or "").lower(), "mp3")


def _download_name(label: str, provider: str, ext: str) -> str:
    """Readable, cross-OS-safe download filename, e.g. 'Rachel-elevenlabs.mp3'.

    Strips characters that are illegal on Windows/macOS (slashes, colons, commas,
    parentheses…) while keeping Unicode letters (accents, CJK).
    """
    base = re.sub(r"[^\w\-. ]", "", f"{label}-{provider}")
    base = re.sub(r"\s+", " ", base).strip().rstrip(".")
    return f"{base or 'audio'}.{ext}"


# Every generated clip is also written here, so it survives a server restart and can be
# played or downloaded again without paying for a new generation.
OUTPUTS = ROOT.parent / "outputs"


def _session_dir(session_id: str) -> Path | None:
    return next(iter(sorted(OUTPUTS.glob(f"*_{session_id}"))), None) if OUTPUTS.exists() else None


def _save_clip(session_id: str, text: str, sel: Selection, res) -> None:
    folder = _session_dir(session_id)
    if folder is None:
        folder = OUTPUTS / f"{datetime.now():%Y-%m-%d_%H%M%S}_{session_id}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "texte.txt").write_text(text, encoding="utf-8")
    ext = _ext_for(res.mime)
    name = _download_name(f"{sel.label}-{sel.provider}", sel.model.split("/")[-1], ext)
    (folder / f"{sel.id}__{name}").write_bytes(res.audio)


async def _voices_context(lang: str, *, refresh: bool = False) -> dict:
    fetched = await voice_catalog.fetch_all(PROVIDERS, refresh=refresh)
    groups = voice_catalog.groups_for_language(fetched, PROVIDER_LABELS, lang)
    languages = voice_catalog.available_languages(fetched)
    return {
        "groups": groups,
        "languages": [(code, voice_catalog.language_name(code)) for code in languages],
        "current_lang": lang,
        "provider_labels": PROVIDER_LABELS,
    }


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    ctx = await _voices_context(DEFAULT_LANG)
    ctx["request"] = request
    ctx["sample_text"] = SAMPLE_TEXT[DEFAULT_LANG]
    ctx["sample_texts"] = SAMPLE_TEXT  # passed as-is; template uses | tojson
    return templates.TemplateResponse(request, "index.html", ctx)


@app.get("/voices", response_class=HTMLResponse)
async def voices(request: Request, language: str = DEFAULT_LANG, refresh: bool = False):
    # Query param is "language" to match the <select name="language"> that triggers it
    # (and the POST /generate form field), so switching language in the UI actually filters.
    ctx = await _voices_context(language, refresh=refresh)
    ctx["request"] = request
    return templates.TemplateResponse(request, "_voices.html", ctx)


@app.post("/generate", response_class=HTMLResponse)
async def generate(
    request: Request,
    text: Annotated[str, Form()],
    language: Annotated[str, Form()] = DEFAULT_LANG,
    selected: Annotated[list[str], Form()] = [],
):
    fetched = await voice_catalog.fetch_all(PROVIDERS)
    items: list[tuple[Selection, object]] = []
    seen: set[str] = set()
    for token in selected:
        try:
            provider_name, model, voice = token.split("|", 2)
        except ValueError:
            continue
        provider = PROVIDERS.get(provider_name)
        if not provider:
            continue
        oid = option_id(provider_name, model, voice)
        if oid in seen:
            continue
        seen.add(oid)
        resolved = voice_catalog.resolve_voice(fetched, provider_name, model, voice)
        label = resolved.name if resolved else voice
        sel = Selection(
            id=oid, label=label, provider=provider_name,
            model=model, voice=voice, language=language or None,
        )
        items.append((sel, provider))

    session_id = SYNTH.start_session(text, items)
    return templates.TemplateResponse(
        request, "_card_grid.html",
        {"session_id": session_id, "selected": [s for s, _ in items]},
    )


@app.get("/result/{session_id}/{option_id}", response_class=HTMLResponse)
async def result(request: Request, session_id: str, option_id: str):
    option = SYNTH.get_selection(session_id, option_id)
    res = SYNTH.get(session_id, option_id)
    if option is None or res is None:
        raise HTTPException(404, "unknown session or option")

    if res.status == "pending":
        return templates.TemplateResponse(
            request, "card_loading.html", {"option": option, "session_id": session_id},
        )
    if res.status == "error":
        return templates.TemplateResponse(
            request, "card_error.html",
            {
                "option": option, "session_id": session_id,
                "error_msg": res.error_msg, "latency_ms": res.latency_ms,
            },
        )
    ext = _ext_for(res.mime)
    return templates.TemplateResponse(
        request, "card_done.html",
        {
            "option": option, "session_id": session_id, "latency_ms": res.latency_ms,
            "ext": ext, "char_count": res.char_count, "cost_usd": res.cost_usd,
            "download_name": _download_name(option.label, option.provider, ext),
        },
    )


@app.post("/retry/{session_id}/{option_id}", response_class=HTMLResponse)
async def retry(request: Request, session_id: str, option_id: str):
    option = SYNTH.retry(session_id, option_id)
    if option is None:
        raise HTTPException(404, "unknown session or option")
    return templates.TemplateResponse(
        request, "card_loading.html", {"option": option, "session_id": session_id},
    )


@app.get("/audio/{session_id}/{option_id}.{ext}")
async def audio(session_id: str, option_id: str, ext: str):
    res = SYNTH.get(session_id, option_id)
    if res is not None and res.status == "done" and res.audio is not None:
        return Response(content=res.audio, media_type=res.mime or "audio/mpeg")
    # Not in memory (server restarted, or a newer generation replaced it): use the saved copy.
    if re.fullmatch(r"\w+", session_id) and re.fullmatch(r"\w+", option_id):
        folder = _session_dir(session_id)
        saved = next(folder.glob(f"{option_id}__*"), None) if folder else None
        if saved:
            mime = next((m for m, e in _MIME_TO_EXT.items() if e == saved.suffix[1:]), None)
            return Response(content=saved.read_bytes(), media_type=mime or "audio/mpeg")
    raise HTTPException(404, "audio not available")
