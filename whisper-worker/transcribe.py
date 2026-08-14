"""faster-whisper wrapper. Isolated so align.py stays testable without the model."""

from __future__ import annotations

import os
import threading
from typing import Any

_lock = threading.Lock()
_model = None
_load_error: str | None = None
_status = "unloaded"  # unloaded | loading | ready | error
_device = ""
_model_name = ""


def pick_device() -> str:
    env = (os.environ.get("WHISPER_DEVICE") or "").strip()
    if env:
        return env
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda"
    except Exception:
        pass
    return "cpu"


def pick_model(device: str) -> str:
    env = (os.environ.get("WHISPER_MODEL") or "").strip()
    if env:
        return env
    return "large-v3" if device == "cuda" else "small"


def pick_compute_type(device: str) -> str:
    env = (os.environ.get("WHISPER_COMPUTE_TYPE") or "").strip()
    if env:
        return env
    return "float16" if device == "cuda" else "int8"


def status() -> dict[str, Any]:
    return {
        "status": _status,
        "model": _model_name,
        "device": _device,
        "error": _load_error,
    }


def load_model() -> None:
    """Load (or reload after error). Safe to call from a background thread."""
    global _model, _load_error, _status, _device, _model_name
    with _lock:
        if _model is not None:
            return
        _status = "loading"
        _load_error = None
        device = pick_device()
        name = pick_model(device)
        compute = pick_compute_type(device)
        _device = device
        _model_name = name
        try:
            from faster_whisper import WhisperModel

            _model = WhisperModel(name, device=device, compute_type=compute)
            _status = "ready"
        except Exception as e:
            _model = None
            _status = "error"
            _load_error = str(e)[:500]
            raise


def transcribe_words(audio_path: str, language: str | None = None) -> tuple[list[dict], float, str | None]:
    """
    Returns (words, duration_sec, detected_language).
    Each word: {word, start, end}.
    """
    load_model()
    assert _model is not None
    lang = (language or "").strip() or None
    segments, info = _model.transcribe(
        audio_path,
        word_timestamps=True,
        language=lang,
        vad_filter=True,
    )
    words: list[dict] = []
    duration = 0.0
    for seg in segments:
        if getattr(seg, "end", None):
            duration = max(duration, float(seg.end))
        for w in getattr(seg, "words", None) or []:
            token = (getattr(w, "word", None) or "").strip()
            if not token:
                continue
            start = float(getattr(w, "start", 0.0) or 0.0)
            end = float(getattr(w, "end", start) or start)
            words.append({"word": token, "start": start, "end": end})
            duration = max(duration, end)
    detected = getattr(info, "language", None)
    info_dur = getattr(info, "duration", None)
    if info_dur:
        duration = max(duration, float(info_dur))
    return words, duration, detected
