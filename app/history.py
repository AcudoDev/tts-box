"""Comparisons on disk: one folder per generation, `outputs/<date>_<session>/`.

- texte.txt      the text that was read
- session.json   language and, for each clip, voice, status, latency, cost or error
- avis.json      the user's ratings (1-5) and duel results
- <id>__<name>   the audio files

The disk is the only store: a comparison stays playable, rateable and retryable after a
restart. Folders made before session.json existed are read from their file names.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app.labels import PROVIDER_LABELS
from app.synthesizer import Result
from app.voice_catalog import Selection

OUTPUTS = Path(__file__).resolve().parent.parent / "outputs"

_FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})(\d{2})_(\w+)$")
_LEGACY_RE = re.compile(rf"^(.*)-({'|'.join(PROVIDER_LABELS)})-(.*)$")

MIME_TO_EXT = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/ogg": "ogg",
}
EXT_TO_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg"}


def download_name(label: str, suffix: str, ext: str) -> str:
    """Readable, cross-OS-safe file name, e.g. 'Rachel-elevenlabs.mp3'.

    Strips characters that are illegal on Windows/macOS (slashes, colons, commas,
    parentheses…) while keeping Unicode letters (accents, CJK).
    """
    base = re.sub(r"[^\w\-. ]", "", f"{label}-{suffix}")
    base = re.sub(r"\s+", " ", base).strip().rstrip(".")
    return f"{base or 'audio'}.{ext}"


def session_dir(session_id: str) -> Path | None:
    if not re.fullmatch(r"\w+", session_id) or not OUTPUTS.exists():
        return None
    return next(iter(sorted(OUTPUTS.glob(f"*_{session_id}"))), None)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def create(session_id: str, text: str, language: str, selections: list[Selection]) -> None:
    folder = OUTPUTS / f"{datetime.now():%Y-%m-%d_%H%M%S}_{session_id}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "texte.txt").write_text(text, encoding="utf-8")
    _write(folder / "session.json", {
        "language": language,
        "clips": [
            {"id": s.id, "label": s.label, "provider": s.provider, "model": s.model,
             "voice": s.voice, "status": "pending"}
            for s in selections
        ],
    })


def _update_clip(folder: Path, clip_id: str, **values) -> None:
    data = _read(folder / "session.json", None)
    if data is None:
        return
    for clip in data["clips"]:
        if clip["id"] == clip_id:
            clip.update(values)
    _write(folder / "session.json", data)


def mark_pending(session_id: str, clip_id: str) -> None:
    if folder := session_dir(session_id):
        _update_clip(folder, clip_id, status="pending", error=None)


def record(session_id: str, sel: Selection, res: Result) -> None:
    """Store a finished clip (audio + facts) or its error."""
    folder = session_dir(session_id)
    if folder is None:
        raise FileNotFoundError(f"session {session_id}")
    name = None
    if res.audio is not None:
        ext = MIME_TO_EXT.get((res.mime or "").lower(), "mp3")
        name = download_name(f"{sel.label}-{sel.provider}", sel.model.split("/")[-1], ext)
        (folder / f"{sel.id}__{name}").write_bytes(res.audio)
    _update_clip(folder, sel.id, status=res.status, file=name, latency_ms=res.latency_ms,
                 cost_usd=res.cost_usd, error=res.error_msg)


def save_opinion(session_id: str, ratings: dict[str, int], duels: list) -> bool:
    folder = session_dir(session_id)
    if folder is None:
        return False
    _write(folder / "avis.json", {"ratings": ratings, "duels": duels})
    return True


def audio_file(session_id: str, clip_id: str) -> Path | None:
    folder = session_dir(session_id)
    if folder is None or not re.fullmatch(r"\w+", clip_id):
        return None
    return next(folder.glob(f"{clip_id}__*"), None)


def _legacy_clips(folder: Path, known: dict[str, dict]) -> list[dict]:
    clips = []
    for path in sorted(folder.glob("*__*")):
        clip_id, name = path.name.split("__", 1)
        clip = {"id": clip_id, "status": "done", "file": name}
        if clip_id in known:
            clip |= known[clip_id]
        elif m := _LEGACY_RE.match(path.name.split("__", 1)[1].rsplit(".", 1)[0]):
            clip |= {"label": m[1], "provider": m[2], "model": m[3], "voice": None}
        else:
            clip |= {"label": name, "provider": "", "model": "", "voice": None}
        clips.append(clip)
    return clips


def load(folder: Path, known: dict[str, dict], is_running: Callable[[str, str], bool]) -> dict | None:
    """One comparison. `known` maps a clip id to its voice, for folders without session.json."""
    m = _FOLDER_RE.match(folder.name)
    if not m:
        return None
    session_id = m[5]
    text_file = folder / "texte.txt"
    data = _read(folder / "session.json", None)
    clips = data["clips"] if data else _legacy_clips(folder, known)
    for clip in clips:
        if clip["status"] == "pending" and not is_running(session_id, clip["id"]):
            clip |= {"status": "error", "error": "interrupted"}   # server stopped meanwhile
    opinion = _read(folder / "avis.json", {})
    return {
        "id": session_id,
        "date": f"{m[1]}T{m[2]}:{m[3]}:{m[4]}",
        "text": text_file.read_text(encoding="utf-8") if text_file.exists() else "",
        "language": data["language"] if data else None,
        "clips": clips,
        "ratings": opinion.get("ratings", {}),
        "duels": opinion.get("duels", []),
    }


def has_legacy() -> bool:
    """Whether some folder can only be named with the providers' catalogue."""
    return OUTPUTS.exists() and any(
        p.is_dir() and not (p / "session.json").exists() for p in OUTPUTS.iterdir())


def load_all(known: dict[str, dict], is_running: Callable[[str, str], bool]) -> list[dict]:
    """Every comparison, newest first; empty ones are left out."""
    if not OUTPUTS.exists():
        return []
    folders = sorted((p for p in OUTPUTS.iterdir() if p.is_dir()), reverse=True)
    sessions = (load(f, known, is_running) for f in folders)
    return [s for s in sessions if s and s["clips"]]
