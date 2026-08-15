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

# pip install whisperx pulls the CPU torch wheel. WhisperX needs the CUDA build
# on the GPU PC. Do not run this on the karaoke PC. Use the venv python, not
# system python. --force-reinstall is required: a newer CPU 2.8.0 will otherwise
# block an older CUDA wheel.
CUDA_TORCH_INDEX = "https://download.pytorch.org/whl/cu126"
CUDA_TORCH_PIP = (
    "--upgrade --force-reinstall torch torchaudio "
    f"--index-url {CUDA_TORCH_INDEX}"
)


def _device() -> str:
    return (os.environ.get("WHISPER_DEVICE") or "cuda").strip() or "cuda"


def cuda_torch_install_message() -> str:
    return (
        "Torch not compiled with CUDA enabled. "
        "pip install whisperx pulled a CPU-only PyTorch into .venv "
        "(system python can still have CUDA — that is a different install). "
        "On the GPU PC (the 4060 Ti, not the karaoke PC), inside whisper-worker: "
        r".\.venv\Scripts\python.exe -m pip install " + CUDA_TORCH_PIP + " "
        "then restart .\\run.ps1"
    )


def torch_cuda_ok() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def available() -> bool:
    """Import works and the configured device can actually run WhisperX."""
    global _import_error
    try:
        import whisperx  # noqa: F401
    except Exception as e:
        _import_error = str(e)
        return False
    if _device() != "cuda":
        _import_error = None
        return True
    if torch_cuda_ok():
        _import_error = None
        return True
    try:
        import torch

        compiled = getattr(torch.version, "cuda", None)
        if compiled:
            _import_error = (
                f"torch CUDA {compiled} is compiled but not available "
                "(driver or GPU not visible to this Python)"
            )
        else:
            _import_error = "Torch not compiled with CUDA enabled"
    except Exception as e:
        _import_error = f"torch import failed: {e}"
    return False


def missing_message() -> str:
    detail = _import_error or "No module named 'whisperx'"
    if "not compiled with CUDA" in detail or "torch CUDA" in detail:
        return cuda_torch_install_message() if "not compiled" in detail else (
            f"{detail}. On the GPU PC inside whisper-worker: "
            r".\.venv\Scripts\python.exe -m pip install " + CUDA_TORCH_PIP + " "
            "then restart .\\run.ps1"
        )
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


def _load_align_model(language: str, device: str):
    if device == "cuda" and not torch_cuda_ok():
        raise RuntimeError(missing_message())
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
        "torch_cuda": torch_cuda_ok(),
    }


def preload(language: str = "en") -> None:
    if not available():
        return
    _load_align_model((language or "en").strip() or "en", _device())
