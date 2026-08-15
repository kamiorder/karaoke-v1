"""Optional WhisperX forced alignment of official Genius lyrics.

Does not replace faster-whisper. When whisperx is installed, official line
text is pinned to the waveform (better MV timing). On any failure the
worker falls back to the existing Whisper word match.
"""

from __future__ import annotations

import os
import threading
from typing import Any

from align import is_nonsingable, is_parenthetical

_lock = threading.Lock()
_models: dict[str, tuple[Any, Any]] = {}


_import_error: str | None = None


def available() -> bool:
    global _import_error
    try:
        import whisperx  # noqa: F401

        _import_error = None
        return True
    except Exception as e:
        _import_error = str(e)
        return False


def missing_message() -> str:
    detail = _import_error or "No module named 'whisperx'"
    return (
        f"{detail}. Install on the GPU PC inside whisper-worker: "
        r'.\.venv\Scripts\python.exe -m pip install -U pip whisperx '
        "then restart .\\run.ps1 (Linux: .venv/bin/python -m pip install whisperx && ./run.sh)."
    )


def official_texts(lines: list) -> list[str]:
    """Main sung lines only — cues and backing stay out of the aligner."""
    out: list[str] = []
    for raw in lines or []:
        text = str(raw.get("text") if isinstance(raw, dict) else raw or "").strip()
        if not text or is_nonsingable(text) or is_parenthetical(text):
            continue
        out.append(text)
    return out


def flatten_words(result: dict) -> list[dict]:
    words: list[dict] = []
    for seg in (result or {}).get("segments") or []:
        for w in seg.get("words") or []:
            if not isinstance(w, dict):
                continue
            token = str(w.get("word") or "").strip()
            if not token:
                continue
            try:
                start = float(w.get("start"))
            except (TypeError, ValueError):
                continue
            end = w.get("end")
            try:
                end_f = float(end) if end is not None else start
            except (TypeError, ValueError):
                end_f = start
            words.append({"word": token, "start": start, "end": end_f})
    return words


def _device() -> str:
    return (os.environ.get("WHISPER_DEVICE") or "cuda").strip() or "cuda"


def _load_align_model(language: str, device: str):
    key = f"{language}:{device}"
    with _lock:
        if key in _models:
            return _models[key]
        import whisperx

        model_a, meta = whisperx.load_align_model(language_code=language, device=device)
        _models[key] = (model_a, meta)
        return model_a, meta


def align_official(
    audio_path: str, lines: list, language: str | None
) -> tuple[list[dict], float, str]:
    """Force-align official lyrics to audio. Raises on failure."""
    import whisperx

    texts = official_texts(lines)
    if not texts:
        raise RuntimeError("no singable lines to force-align")
    audio = whisperx.load_audio(audio_path)
    sr = 16000
    duration = float(len(audio)) / float(sr)
    if duration <= 0.1:
        raise RuntimeError("audio too short for WhisperX")
    lang = (language or "en").strip() or "en"
    device = _device()
    model_a, meta = _load_align_model(lang, device)
    segments = [{"start": 0.0, "end": duration, "text": " ".join(texts)}]
    result = whisperx.align(
        segments,
        model_a,
        meta,
        audio,
        device,
        return_char_alignments=False,
    )
    words = flatten_words(result if isinstance(result, dict) else {})
    if not words:
        raise RuntimeError("WhisperX returned no word times")
    return words, duration, lang


def status() -> dict[str, Any]:
    langs = sorted({k.split(":", 1)[0] for k in _models})
    return {
        "available": available(),
        "loaded_languages": langs,
        "device": _device() if _models else "",
    }


def preload(language: str = "en") -> None:
    if not available():
        return
    _load_align_model((language or "en").strip() or "en", _device())
