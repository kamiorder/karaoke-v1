"""faster-whisper wrapper. Isolated so align.py stays testable without the model."""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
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


def _nvidia_lib_dirs() -> list[str]:
    """Locate pip-installed NVIDIA CUDA/cuDNN DLL dirs (Windows + Linux)."""
    found: list[str] = []
    seen: set[str] = set()
    modules = (
        "nvidia.cublas",
        "nvidia.cublas.lib",
        "nvidia.cudnn",
        "nvidia.cudnn.lib",
        "nvidia.cuda_runtime",
        "nvidia.cuda_runtime.lib",
        "nvidia.cuda_nvrtc",
        "nvidia.cuda_nvrtc.lib",
    )
    for name in modules:
        try:
            mod = __import__(name, fromlist=["*"])
        except Exception:
            continue
        file = getattr(mod, "__file__", None)
        if not file:
            continue
        root = Path(file).resolve().parent
        candidates = [root, root / "bin", root / "lib", root / "lib" / "x64"]
        for p in candidates:
            if not p.is_dir():
                continue
            key = str(p)
            if key in seen:
                continue
            seen.add(key)
            found.append(key)
    return found


def prepend_cuda_libs() -> None:
    """Make pip CUDA 12 DLLs visible before CTranslate2 loads.

    On Windows, a game driver is not enough — CTranslate2 needs cublas64_12.dll.
    Installing nvidia-cublas-cu12 / nvidia-cudnn-cu12 puts those next to the venv;
    Python 3.8+ still will not find them unless we add_dll_directory + PATH.
    """
    extra = _nvidia_lib_dirs()
    if not extra:
        return
    os.environ["PATH"] = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    if os.name != "nt":
        os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(
            extra + [os.environ.get("LD_LIBRARY_PATH", "")]
        )
    adder = getattr(os, "add_dll_directory", None)
    if adder:
        for d in extra:
            try:
                adder(d)
            except OSError:
                pass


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


def load_model(name: str | None = None) -> None:
    """Load (or switch) the faster-whisper model. Safe from a background thread."""
    global _model, _load_error, _status, _device, _model_name
    with _lock:
        device = pick_device()
        want = (name or "").strip() or pick_model(device)
        if _model is not None and _model_name == want and _status == "ready":
            return
        _status = "loading"
        _load_error = None
        _model = None
        compute = pick_compute_type(device)
        _device = device
        _model_name = want
        try:
            prepend_cuda_libs()
            from faster_whisper import WhisperModel

            _model = WhisperModel(want, device=device, compute_type=compute)
            _status = "ready"
        except Exception as e:
            _model = None
            _status = "error"
            msg = str(e)
            if "cublas" in msg.lower() or "cudnn" in msg.lower():
                msg += (
                    " — CUDA 12 runtime DLLs missing. On the Whisper PC run: "
                    r'.\.venv\Scripts\python.exe -m pip install "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*" '
                    "then restart the worker. A game driver is not enough."
                )
            _load_error = msg[:500]
            raise RuntimeError(msg) from e


def _transcribe_once(
    audio_path: str,
    language: str | None,
    vad: bool,
    prompt: str | None = None,
) -> tuple[list[dict], float, str | None, Any]:
    # Music is not speech: VAD and the default no-speech gate drop sung lines.
    # Lower those so quieter / less-clear vocals still produce word times.
    segments, info = _model.transcribe(
        audio_path,
        word_timestamps=True,
        language=language,
        vad_filter=vad,
        initial_prompt=prompt or None,
        no_speech_threshold=0.2,
        log_prob_threshold=-1.2,
        compression_ratio_threshold=2.8,
        condition_on_previous_text=True,
    )
    words: list[dict] = []
    duration = 0.0
    for seg in segments:
        if getattr(seg, "end", None):
            duration = max(duration, float(seg.end))
        seg_words = list(getattr(seg, "words", None) or [])
        if seg_words:
            for w in seg_words:
                token = (getattr(w, "word", None) or "").strip()
                if not token:
                    continue
                start = float(getattr(w, "start", 0.0) or 0.0)
                end = float(getattr(w, "end", start) or start)
                words.append({"word": token, "start": start, "end": end})
                duration = max(duration, end)
        else:
            # No word timings — split the segment text across its time span
            text = (getattr(seg, "text", None) or "").strip()
            start = float(getattr(seg, "start", 0.0) or 0.0)
            end = float(getattr(seg, "end", start) or start)
            toks = [
                t
                for t in re.findall(
                    r"[A-Za-z0-9']+|[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]+",
                    text,
                )
                if t
            ]
            if not toks:
                words.append({"word": "♪", "start": start, "end": max(end, start + 0.3)})
                duration = max(duration, end)
                continue
            span = max(end - start, 0.05 * len(toks))
            step = span / len(toks)
            for i, tok in enumerate(toks):
                t0 = start + i * step
                words.append({"word": tok, "start": t0, "end": t0 + step})
            duration = max(duration, end)
    detected = getattr(info, "language", None)
    return words, duration, detected, info


def transcribe_words(
    audio_path: str,
    language: str | None = None,
    prompt: str | None = None,
    model: str | None = None,
) -> tuple[list[dict], float, str | None]:
    """
    Returns (words, duration_sec, detected_language).
    Each word: {word, start, end}.
    """
    load_model(model)
    assert _model is not None
    lang = (language or "").strip() or None
    hint = (prompt or "").strip() or None
    # VAD on music often keeps a few spoken-like seconds and drops the rest
    # of the singing — that is why only one or two lyric lines get times.
    words, duration, detected, info = _transcribe_once(
        audio_path, lang, vad=False, prompt=hint
    )
    if not words:
        words, duration, detected, info = _transcribe_once(
            audio_path, lang, vad=True, prompt=hint
        )
    info_dur = getattr(info, "duration", None)
    if info_dur:
        duration = max(duration, float(info_dur))
    return words, duration, detected
