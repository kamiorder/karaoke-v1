"""Choose WhisperX force-align vs faster-whisper. Karaoke contract stays the same."""

from __future__ import annotations

import os
import sys


def requested() -> str:
    raw = (os.environ.get("WHISPER_ALIGNER") or "auto").strip().lower()
    if raw in ("whisper", "faster-whisper", "fw"):
        return "whisper"
    if raw in ("whisperx", "x"):
        return "whisperx"
    return "auto"


WHISPER_MODELS = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v2",
    "large-v3",
)


def whisperx_ok() -> bool:
    try:
        import whisperx_align

        return bool(whisperx_align.available())
    except Exception:
        return False


def preferred() -> str:
    want = requested()
    if want == "whisper":
        return "whisper"
    if whisperx_ok():
        return "whisperx"
    if want == "whisperx":
        sys.stderr.write(
            "WHISPER_ALIGNER=whisperx but whisperx is not installed; using faster-whisper.\n"
        )
    return "whisper"


def resolve(request_aligner: str | None) -> str:
    """Per-request choice from karaoke, else worker default."""
    raw = (request_aligner or "").strip().lower()
    if raw in ("whisper", "faster-whisper", "fw"):
        return "whisper"
    if raw in ("whisperx", "x"):
        if whisperx_ok():
            return "whisperx"
        sys.stderr.write("Requested WhisperX but it is not installed; using faster-whisper.\n")
        return "whisper"
    return preferred()


def options() -> list[dict]:
    x = whisperx_ok()
    out = [
        {
            "id": "whisperx",
            "aligner": "whisperx",
            "model": "",
            "label": "WhisperX — official lyrics (best timing)",
            "available": x,
        }
    ]
    for name in WHISPER_MODELS:
        out.append(
            {
                "id": f"whisper:{name}",
                "aligner": "whisper",
                "model": name,
                "label": f"Whisper {name}",
                "available": True,
            }
        )
    return out
