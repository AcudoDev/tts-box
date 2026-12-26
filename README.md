# 🎙️ TTS Box

> Compare text-to-speech voices from every major provider — side by side, on the same text.

[![CI](https://github.com/AcudoDev/tts-box/actions/workflows/ci.yml/badge.svg)](https://github.com/AcudoDev/tts-box/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
![No build step](https://img.shields.io/badge/build-none-success.svg)

Pick a language, browse **every voice** your configured providers expose, tick a few, type some text, and hear them render side by side. Light & dark, mobile-first, zero build step.

<p align="center">
  <img src="docs/screenshot.png" alt="TTS Box — light theme" width="49%" />
  <img src="docs/screenshot-dark.png" alt="TTS Box — dark theme" width="49%" />
</p>

**Providers:** ElevenLabs · OpenAI · Azure Speech · Cartesia · Murf · OpenRouter (Gemini, MAI-Voice, Grok, MiniMax, Deepgram, Qwen, Seed, Fish Audio, Inworld, Chatterbox, Voxtral, Kokoro, HeyGen, Speechify, AssemblyAI, StepFun, and whatever OpenRouter adds next) — hundreds of voices in one place.

---

## ✨ Features

- 🔍 **Live model & voice discovery** — OpenRouter and ElevenLabs models (with their prices) and every voice are fetched from the providers' APIs at runtime (cached 1 h), never hard-coded. A new model or voice just appears. Hit **↻ refresh voices** to re-fetch.
- 🌍 **Language-aware** — choose a target language and the catalog narrows to it: voices native to that language show their **flag**, while multilingual generalists (OpenAI, Gemini…) show a 🌐 and stay available for any language.
- ⚡ **Streaming comparison** — results stream in as each provider responds; play and download each clip (`↓ DL`).
- 💸 **Cost estimate** per clip, so you compare price as well as quality.
- 🎨 **Light & dark themes** — follows your OS, with a manual toggle, built on a tokenized design system.
- 📱 **Mobile-first & responsive** — designed for a phone first; sticky filter bar and a sticky **Generate** button always within thumb's reach.
- ♿ **Accessible** — keyboard navigation, screen-reader live regions, visible focus rings, `prefers-reduced-motion`.
- 🧩 **One-file providers** — add a TTS provider in a single Python file plus one line in the registry.
- 🔒 **Local & private** — no accounts, no database, your API keys never leave your `.env`.
- 🛠️ **Zero build step** — FastAPI + HTMX + vanilla CSS. No bundler, no `npm`, no framework.

## 🚀 Quick start

**Prerequisite:** [**uv**](https://docs.astral.sh/uv/getting-started/installation/) — it installs and manages Python 3.12+ for you.

```bash
git clone https://github.com/AcudoDev/tts-box.git
cd tts-box
cp .env.example .env          # add at least one provider key (see below)
uv sync                       # creates the venv + installs everything
uv run uvicorn app.main:app
```

Open **<http://127.0.0.1:8000>**. A missing key simply hides that provider — no error — so you only need **one** key to start.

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

1. **Pick a language.** The catalog narrows to voices that speak it.
2. **Search / filter** by name or gender, expand a provider, and tick the voices to compare. **★ Save selection** remembers your picks in the browser.
3. **Type your text** and click **Generate** (or press `Ctrl+Enter`).
4. **Listen.** Cards stream in as each provider responds — play, compare latency & cost, and **↓ DL** to download.

> Every clip is also saved in `outputs/<date>_<session>/` (with the text in `texte.txt`), so it can still be played or downloaded after a restart without paying again. Delete that folder whenever you like.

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
- **One rule for language.** A voice with a declared language appears only under that language and shows its flag; a voice with no language is a generalist shown under every language with a 🌐.
- **Server-rendered, no SPA.** Routes return HTML fragments swapped in by HTMX; theming and small interactions are native CSS custom properties + a few lines of vanilla JS.
- **No duplicates.** OpenRouter models from vendors that have a direct integration here (e.g. ElevenLabs) are hidden while that integration works, because it exposes your account's own voices. Without a working ElevenLabs key, its models stay available through OpenRouter. Everything else OpenRouter offers (Gemini, Voxtral, MAI-Voice…) goes through OpenRouter; models past their `expiration_date` are hidden.

## 📦 Tech stack

[FastAPI](https://fastapi.tiangolo.com/) · [HTMX](https://htmx.org/) · [Jinja2](https://jinja.palletsprojects.com/) · [httpx](https://www.python-httpx.org/) · [pytest](https://docs.pytest.org/) + [respx](https://lundberg.github.io/respx/) · [Ruff](https://docs.astral.sh/ruff/) · [uv](https://docs.astral.sh/uv/). No JavaScript build step.

## 🙏 Credits

Country flags by [flag-icons](https://github.com/lipis/flag-icons) (MIT). Fonts: [Inter](https://rsms.me/inter/) & [JetBrains Mono](https://www.jetbrains.com/lp/mono/).

## 📄 License

[MIT](LICENSE) © AcudoDev
