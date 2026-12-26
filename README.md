# 🎙️ TTS Box

> Compare text-to-speech voices from every major provider — side by side, on the same text.

[![CI](https://github.com/AcudoDev/tts-box/actions/workflows/ci.yml/badge.svg)](https://github.com/AcudoDev/tts-box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
![No build step](https://img.shields.io/badge/build-none-success.svg)

Pick a language, tick voices from any provider, listen to them read the same text, rate them, settle close calls in blind duels, and see which one is worth its price. The interface is in French. Light & dark, mobile-friendly, zero build step.

<p align="center">
  <img src="docs/screenshot.png" alt="TTS Box — light theme" width="49%" />
  <img src="docs/screenshot-dark.png" alt="TTS Box — dark theme" width="49%" />
</p>

**Providers:** ElevenLabs · OpenAI · Azure Speech · Cartesia · Murf · OpenRouter (Gemini, MAI-Voice, Grok, MiniMax, Deepgram, Qwen, Seed, Fish Audio, Inworld, Chatterbox, Voxtral, Kokoro, HeyGen, Speechify, AssemblyAI, StepFun, and whatever OpenRouter adds next) — hundreds of voices in one place.

---

## ✨ Features

- 🔍 **Live model & voice discovery** — OpenRouter and ElevenLabs models (with their prices) and every voice are fetched from the providers' APIs at runtime (cached 1 h), never hard-coded. A new model or voice just appears. Hit **Actualiser la liste** to re-fetch.
- 🌍 **Language-aware** — choose a target language and the catalog narrows to it: native voices are picked first, while multilingual generalists (OpenAI, Gemini…) stay available for any language.
- 🆕 **Newest first** — models are sorted by date by default. Each row says which date it is: the vendor's release date, or the day the model joined OpenRouter. No published date, no guess.
- 🧪 **Never tested yet** — each model says whether you have tried it and how you rated it; one click picks the 8 newest you have never heard.
- 💸 **Cost before you generate** — an estimate for the whole selection, with a second click above $0.50, and a price per hour of audio for every model.
- 🎧 **One player for everything** — keyboard-driven (`Space`, `↑` `↓`, `1`-`5`), waveforms, same loudness for every voice, and an option to switch voice at the same point of the text.
- 🙈 **Blind mode and duels** — hide the names while rating, then settle close calls A against B.
- 🏆 **Summary** — ranking, best value, and preference plotted against price, for one comparison or all of them.
- 🗂️ **History** — every comparison, with its ratings, is kept in `outputs/`: replay it for free, or start again with the same text and voices.
- 🚨 **Clear failures** — a provider whose key is refused is named instead of silently missing; failed clips say why and can be retried.
- 🎨 **Light & dark themes** — follows your OS, with a manual toggle.
- ♿ **Accessible** — highly legible typeface, adjustable text size, full keyboard use, screen-reader announcements, visible focus, `prefers-reduced-motion`.
- 🧩 **One-file providers** — add a TTS provider in a single Python file plus one line in the registry.
- 🔒 **Local & private** — no accounts, no database, your API keys stay in your `.env`.
- 🛠️ **Zero build step** — FastAPI + plain JavaScript and CSS. No bundler, no `npm`, no framework.

## 🚀 Quick start

**Prerequisite:** [**uv**](https://docs.astral.sh/uv/getting-started/installation/) — it installs and manages Python 3.12+ for you.

```bash
git clone https://github.com/AcudoDev/tts-box.git
cd tts-box
cp .env.example .env          # add at least one provider key (see below)
uv sync                       # creates the venv + installs everything
uv run uvicorn app.main:app
```

Open **<http://127.0.0.1:8000>**. A provider without a key is simply left out, so you only need **one** key to start.

## 🔑 API keys

Put the keys for the providers you want in `.env` (copy from `.env.example`):

| Provider | Env var(s) | Get a key |
|----------|-----------|-----------|
| ElevenLabs | `ELEVENLABS_API_KEY` | <https://elevenlabs.io> |
| OpenAI (until 2027-01-06¹) | `OPENAI_API_KEY` | <https://platform.openai.com> |
| Azure Speech | `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` | <https://portal.azure.com> |
| Cartesia | `CARTESIA_API_KEY` | <https://cartesia.ai> |
| Murf | `MURF_API_KEY` | <https://murf.ai> |
| OpenRouter | `OPENROUTER_API_KEY` | <https://openrouter.ai> |

¹ OpenAI [shuts down](https://developers.openai.com/api/docs/deprecations) `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` on that date; TTS Box hides them from then on.

## 🎙️ Usage

1. **Préparer** — pick a language and a text, tick models (one voice each by default, open a model to choose others), check the estimated cost, then **Générer** (or `Ctrl+Enter`).
2. **Écouter** — clips arrive as each provider responds. Listen, then rate from 1 to 5: with **Enchaîner** on, your rating plays the next voice. Download what you keep.
3. **Départager** — blind A/B duels between your best-rated voices.
4. **Bilan** — your favourite, the best value and the full ranking.

> Every clip is also saved in `outputs/<date>_<session>/` (text in `texte.txt`, facts in `session.json`, ratings in `avis.json`), so it can still be played or downloaded after a restart without paying again. Delete that folder whenever you like.

## 🧩 Add a provider

1. Create `app/providers/<name>.py` with a class extending `TTSProvider` (use `app/providers/elevenlabs.py` as a template). Implement `list_models` (async), `list_voices`, and `synthesize`. Give each voice a `language` (ISO 639-1) when it's tied to one, or leave it `None` for a language-agnostic voice.
2. Add the class to `PROVIDER_CLASSES` in `app/registry.py`.
3. Add its API-key env var to `.env.example`, then restart the server.

## 🧪 Development

```bash
uv run pytest          # unit tests (HTTP mocked via respx — no network, no keys needed)
uv run ruff check .    # lint
```

CI runs both on every push and pull request (`.github/workflows/ci.yml`).

## 🛠️ How it works

- **Pull, not push.** A small catalog layer (`app/voice_catalog.py`) calls each provider's `list_models()` and `list_voices()` in parallel, caches the result (1 h TTL), and filters it by the selected language. OpenRouter's model list, voices and prices come from `GET /api/v1/models?output_modalities=speech`; ElevenLabs' models and credit multipliers from `GET /v1/models`. Only the small fixed lists of OpenAI, Azure, Cartesia and Murf are kept in code.
- **One rule for language.** A voice with a declared language appears only under that language; a voice with no language is a generalist shown under every language.
- **A JSON API and one page.** `app/main.py` exposes `/api/catalog` and `/api/sessions`; `app/static/` holds the page (one HTML, one CSS, one JS file, no build). The disk is the only store (`app/history.py`): no database, nothing lost on restart.
- **No duplicates.** OpenRouter models from vendors that have a direct integration here (e.g. ElevenLabs) are hidden while that integration works, because it exposes your account's own voices. Without a working ElevenLabs key, its models stay available through OpenRouter. Everything else OpenRouter offers (Gemini, Voxtral, MAI-Voice…) goes through OpenRouter; models past their `expiration_date` are hidden.

## 📦 Tech stack

[FastAPI](https://fastapi.tiangolo.com/) · [httpx](https://www.python-httpx.org/) · [pytest](https://docs.pytest.org/) + [respx](https://lundberg.github.io/respx/) · [Ruff](https://docs.astral.sh/ruff/) · [uv](https://docs.astral.sh/uv/). No JavaScript build step.

## 🙏 Credits

Font: [Atkinson Hyperlegible Next](https://www.brailleinstitute.org/freefont/) (OFL).

## 📄 License

[MIT](LICENSE) © AcudoDev
