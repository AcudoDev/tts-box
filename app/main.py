from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

import truststore
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import history, voice_catalog
from app.dates import model_date
from app.labels import PROVIDER_LABELS, editor_name, model_name
from app.pricing import estimate_cost_usd
from app.registry import PROVIDER_CLASSES, load_providers
from app.synthesizer import Synthesizer, format_error
from app.voice_catalog import Selection, option_id

# Verify HTTPS against the OS trust store instead of certifi's bundle, so the app works
# behind antivirus or corporate TLS inspection (e.g. Kaspersky) whose root CA is only
# installed in the system store. Runs before any HTTPS request (clients are per call).
truststore.inject_into_ssl()
load_dotenv()

STATIC = Path(__file__).resolve().parent / "static"

app = FastAPI()
app.mount("/static", StaticFiles(directory=STATIC), name="static")

PROVIDERS = load_providers()
SYNTH = Synthesizer(on_result=history.record)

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


@app.get("/", response_class=HTMLResponse)
async def index():
    # Cache-buster: a stale cached script or stylesheet would not match new markup.
    version = max(int(p.stat().st_mtime) for p in STATIC.iterdir())
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__V__", str(version)), headers={"cache-control": "no-cache"})


@app.get("/api/catalog")
async def catalog(
    language: Annotated[str, Query(max_length=10)] = "en", refresh: bool = False
):
    """Models and voices that speak `language`, with prices and each provider's state."""
    fetched = await voice_catalog.fetch_all(PROVIDERS, refresh=refresh)
    models = [
        {
            "provider": provider,
            "model": model,
            "name": model_name(model),
            "editor": editor_name(provider, model),
            "usd_per_1k": estimate_cost_usd(provider, model, 1000),
            "date": model_date(provider, model),
            "voices": [
                {"oid": option_id(provider, model, v.id), "id": v.id, "name": v.name,
                 "gender": v.gender, "native": v.language == language}
                for v in voices
            ],
        }
        for provider, by_model in voice_catalog.groups_for_language(
            fetched, PROVIDER_LABELS, language)
        for model, voices in by_model
    ]
    return {
        "languages": voice_catalog.available_languages(fetched),
        "sample": SAMPLE_TEXT.get(language, SAMPLE_TEXT["en"]),
        "models": models,
        "providers": [
            {
                "name": PROVIDER_LABELS.get(cls.name, cls.name),
                "key": cls.api_key_env,
                "configured": cls.name in PROVIDERS,
                "error": format_error(e) if (e := voice_catalog.errors.get(cls.name)) else None,
            }
            for cls in PROVIDER_CLASSES
        ],
    }


async def _known_voices() -> dict[str, dict]:
    """Clip id → voice, to name the clips of folders saved before session.json existed."""
    fetched = await voice_catalog.fetch_all(PROVIDERS)
    return {
        option_id(p, m, v.id): {"label": v.name, "provider": p, "model": m, "voice": v.id}
        for p, by_model in fetched.items() for m, voices in by_model.items() for v in voices
    }


def _with_names(session: dict) -> dict:
    for c in session["clips"]:
        c["name"] = model_name(c["model"])
        c["editor"] = editor_name(c["provider"], c["model"])
        c["usd_per_1k"] = estimate_cost_usd(c["provider"], c["model"], 1000)
    return session


@app.get("/api/sessions")
async def sessions():
    # Past comparisons must not wait for the providers unless an old folder needs them.
    known = await _known_voices() if history.has_legacy() else {}
    return [_with_names(s) for s in history.load_all(known, SYNTH.is_running)]


async def _session_or_404(session_id: str) -> dict:
    folder = history.session_dir(session_id)
    legacy = folder is not None and not (folder / "session.json").exists()
    known = await _known_voices() if legacy else {}
    session = history.load(folder, known, SYNTH.is_running) if folder else None
    if session is None:
        raise HTTPException(404, "unknown session")
    return _with_names(session)


@app.get("/api/sessions/{session_id}")
async def session(session_id: str):
    return await _session_or_404(session_id)


class Generation(BaseModel):
    text: str = Field(min_length=1)
    language: str
    selected: list[str] = Field(min_length=1)   # "provider|model|voice"


@app.post("/api/sessions")
async def generate(body: Generation):
    fetched = await voice_catalog.fetch_all(PROVIDERS)
    chosen: dict[str, Selection] = {}
    for token in body.selected:
        provider, model, voice = (token.split("|", 2) + ["", ""])[:3]
        if provider not in PROVIDERS or not model:
            continue
        oid = option_id(provider, model, voice)
        resolved = voice_catalog.resolve_voice(fetched, provider, model, voice)
        chosen[oid] = Selection(
            id=oid, label=resolved.name if resolved else voice, provider=provider,
            model=model, voice=voice, language=body.language or None,
        )
    if not chosen or not body.text.strip():
        raise HTTPException(422, "nothing to generate")
    session_id = uuid.uuid4().hex[:8]
    # On disk before any paid call: if the folder can't be written, nothing is spent.
    history.create(session_id, body.text, body.language, list(chosen.values()))
    for sel in chosen.values():
        SYNTH.start(session_id, body.text, sel, PROVIDERS[sel.provider])
    return await _session_or_404(session_id)


@app.post("/api/sessions/{session_id}/retry/{clip_id}")
async def retry(session_id: str, clip_id: str):
    current = await _session_or_404(session_id)
    clip = next((c for c in current["clips"] if c["id"] == clip_id), None)
    if clip is None or clip["voice"] is None:
        raise HTTPException(404, "unknown clip")
    if clip["provider"] not in PROVIDERS:
        raise HTTPException(409, "provider has no API key")
    if clip["status"] == "error":
        sel = Selection(
            id=clip_id, label=clip["label"], provider=clip["provider"], model=clip["model"],
            voice=clip["voice"], language=current["language"],
        )
        history.mark_pending(session_id, clip_id)
        SYNTH.start(session_id, current["text"], sel, PROVIDERS[sel.provider])
    return await _session_or_404(session_id)


class Opinion(BaseModel):
    ratings: dict[str, Annotated[int, Field(ge=1, le=5)]]
    duels: list[tuple[str, str, Annotated[float, Field(ge=0, le=1)]]]   # a, b, score of a


@app.put("/api/sessions/{session_id}/opinion", status_code=204)
async def opinion(session_id: str, body: Opinion):
    if not history.save_opinion(session_id, body.ratings, body.duels):
        raise HTTPException(404, "unknown session")


@app.get("/audio/{session_id}/{clip_id}")
async def audio(session_id: str, clip_id: str):
    path = history.audio_file(session_id, clip_id)
    if path is None:
        raise HTTPException(404, "audio not available")
    return FileResponse(
        path, media_type=history.EXT_TO_MIME.get(path.suffix[1:], "audio/mpeg"),
        filename=path.name.split("__", 1)[1], content_disposition_type="inline",
    )
