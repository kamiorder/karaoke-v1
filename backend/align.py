"""Call a remote LAN Whisper worker to time official Genius lyrics."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

import library
from lyrics import join_lyric_fragments

WHISPER_URL = (os.environ.get("WHISPER_URL") or "").strip().rstrip("/")
WHISPER_TOKEN = (os.environ.get("WHISPER_TOKEN") or "").strip()
ALIGN_TIMEOUT = int(os.environ.get("WHISPER_TIMEOUT") or 900)  # 15 min


def worker_configured() -> bool:
    return bool(WHISPER_URL)


def _auth_headers() -> dict[str, str]:
    if not WHISPER_TOKEN:
        return {}
    return {"Authorization": f"Bearer {WHISPER_TOKEN}"}


def probe_worker() -> dict:
    if not WHISPER_URL:
        return {"configured": False, "reachable": False, "url": ""}
    try:
        r = requests.get(f"{WHISPER_URL}/v1/health", headers=_auth_headers(), timeout=1.5)
        if not r.ok:
            return {
                "configured": True,
                "reachable": False,
                "url": WHISPER_URL,
                "error": f"HTTP {r.status_code}",
            }
        data = r.json() if r.content else {}
        return {
            "configured": True,
            "reachable": True,
            "url": WHISPER_URL,
            "model": data.get("model"),
            "device": data.get("device"),
            "status": data.get("status"),
            "aligner": data.get("aligner"),
            "whisperx": data.get("whisperx"),
            "whisperx_error": data.get("whisperx_error"),
            "options": data.get("options") or [],
        }
    except Exception as e:
        return {
            "configured": True,
            "reachable": False,
            "url": WHISPER_URL,
            "error": str(e)[:200],
        }


ALLOWED_ALIGNERS = ("whisper", "whisperx", "faster-whisper", "fw", "x")
ALLOWED_MODELS = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v2",
    "large-v3",
)


def normalize_aligner(raw: str | None) -> str | None:
    s = (raw or "").strip().lower()
    if not s:
        return None
    if s in ("whisperx", "x"):
        return "whisperx"
    if s in ("whisper", "faster-whisper", "fw"):
        return "whisper"
    return None


def normalize_model(raw: str | None) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s in ALLOWED_MODELS:
        return s
    return None


def start_align(
    job_id: str,
    track_id: str,
    aligner: str | None = None,
    model: str | None = None,
) -> None:
    t = threading.Thread(
        target=_run_align, args=(job_id, track_id, aligner, model), daemon=True
    )
    t.start()


def _resolve_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if path:
        return path
    return "ffmpeg"


def _extract_audio(video_path: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        _resolve_ffmpeg(),
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=180,
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            "ffmpeg not found. Install ffmpeg on this PC to extract audio for Whisper."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("ffmpeg timed out extracting audio") from e
    if proc.returncode != 0:
        tail = (proc.stdout or "")[-400:]
        raise RuntimeError(f"ffmpeg failed (exit {proc.returncode}): {tail}")


def _post_align(
    audio_path: Path,
    lines: list[dict],
    language: str | None = None,
    aligner: str | None = None,
    model: str | None = None,
) -> dict:
    deadline = time.time() + ALIGN_TIMEOUT
    last_err = "Whisper worker did not respond"
    lyrics_bytes = json.dumps(lines, ensure_ascii=False).encode("utf-8")
    while time.time() < deadline:
        with open(audio_path, "rb") as f:
            files = {
                "audio": (audio_path.name, f, "audio/wav"),
                "lyrics": ("lyrics.json", lyrics_bytes, "application/json"),
            }
            # Form field too so an older worker that only reads fields still works
            data = {"lyrics": lyrics_bytes.decode("utf-8")}
            if language:
                data["language"] = language
            if aligner:
                data["aligner"] = aligner
            if model:
                data["model"] = model
            try:
                r = requests.post(
                    f"{WHISPER_URL}/v1/align",
                    headers=_auth_headers(),
                    files=files,
                    data=data,
                    timeout=ALIGN_TIMEOUT,
                )
            except requests.RequestException as e:
                last_err = str(e)
                time.sleep(3)
                continue
        if r.status_code == 429:
            last_err = "worker busy"
            time.sleep(5)
            continue
        if not r.ok:
            try:
                err = (r.json() or {}).get("error") or r.text
            except Exception:
                err = r.text
            raise RuntimeError(f"Whisper worker error ({r.status_code}): {str(err)[:400]}")
        payload = r.json()
        if not isinstance(payload, dict):
            raise RuntimeError("Whisper worker returned invalid JSON")
        return payload
    raise RuntimeError(f"Whisper worker unavailable: {last_err}")


def _apply_times(original: list[dict], timed: list) -> list[dict]:
    """Keep official Genius text; copy times by index."""
    out: list[dict] = []
    n = len(timed) if isinstance(timed, list) else 0
    for i, line in enumerate(original):
        text = line.get("text", "") if isinstance(line, dict) else str(line)
        t = None
        if i < n and isinstance(timed[i], dict):
            raw = timed[i].get("time")
            if raw is None:
                raw = timed[i].get("start")
            if raw is not None:
                try:
                    t = round(float(raw), 3)
                except (TypeError, ValueError):
                    t = None
        out.append({"time": t, "text": text})
    from cues import apply_cues

    return apply_cues(out)


def _run_align(
    job_id: str,
    track_id: str,
    aligner: str | None = None,
    model: str | None = None,
) -> None:
    audio_path: Path | None = None
    try:
        if not WHISPER_URL:
            library.update_align_job(
                job_id,
                status="error",
                message="WHISPER_URL is not set. Point it at the LAN worker.",
            )
            return

        track = library.get_track(track_id)
        if not track:
            library.update_align_job(job_id, status="error", message="track not found")
            return
        video = library.get_video(track["video_id"])
        content = library.load_lyrics_content(track["lyrics_id"])
        if not video or not content:
            library.update_align_job(
                job_id, status="error", message="track missing video or lyrics"
            )
            return

        filename = Path(video.get("filename") or "").name
        video_path = library.VIDEOS_DIR / filename
        if not filename or not video_path.is_file():
            library.update_align_job(job_id, status="error", message="video file not found")
            return

        library.TMP_DIR.mkdir(parents=True, exist_ok=True)
        audio_path = library.TMP_DIR / f"{job_id}.wav"

        library.update_align_job(
            job_id,
            status="extracting",
            progress=10.0,
            message="Extracting audio with ffmpeg…",
        )
        _extract_audio(video_path, audio_path)
        if not audio_path.is_file() or audio_path.stat().st_size <= 0:
            raise RuntimeError("ffmpeg produced an empty audio file")

        library.update_align_job(
            job_id,
            status="aligning",
            progress=40.0,
            message="Sending audio to Whisper worker (this can take a few minutes)…",
        )
        official = join_lyric_fragments(content.get("lines") or [])
        payload = _post_align(audio_path, official, aligner=aligner, model=model)
        timed_lines = payload.get("lines") or []
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        applied = _apply_times(official, timed_lines)
        new_times = sum(1 for l in applied if l.get("time") is not None)
        if new_times == 0:
            raise RuntimeError(
                "Whisper returned no timestamps; existing lyrics were left unchanged. "
                f"(worker words={meta.get('word_count')}, matched={meta.get('matched')}, "
                f"unmatched={meta.get('unmatched')}, lines_back={len(timed_lines)})"
            )

        matched = meta.get("matched")
        unmatched = meta.get("unmatched")
        try:
            matched_i = int(matched) if matched is not None else sum(
                1 for l in applied if l.get("time") is not None
            )
        except (TypeError, ValueError):
            matched_i = 0
        try:
            unmatched_i = int(unmatched) if unmatched is not None else 0
        except (TypeError, ValueError):
            unmatched_i = 0

        how = meta.get("method") or "match"
        library.update_align_job(
            job_id,
            status="done",
            progress=100.0,
            matched=matched_i,
            unmatched=unmatched_i,
            proposed=applied,
            message=(
                f"Proposed {matched_i} timed lines ({unmatched_i} unmatched, {how}). "
                "Review Proposed, then click Apply to replace existing lyrics."
            ),
        )
    except Exception as e:
        library.update_align_job(job_id, status="error", message=str(e)[:500])
    finally:
        if audio_path is not None:
            try:
                if audio_path.is_file():
                    audio_path.unlink()
            except OSError:
                pass


def apply_proposal(job_id: str) -> dict:
    """Write a finished job's proposed lines onto the track's existing lyrics."""
    job = library.get_align_job(job_id)
    if not job:
        raise ValueError("align job not found")
    if job.get("status") == "error":
        raise ValueError("cannot apply a failed job")
    proposed = job.get("proposed") or []
    if not proposed:
        raise ValueError("no proposed lyrics to apply")
    track = library.get_track(job["track_id"])
    if not track:
        raise ValueError("track not found")
    library.update_lyrics(track["lyrics_id"], lines=proposed)
    library.update_track(job["track_id"], offset=0.0)
    updated = library.update_align_job(
        job_id,
        status="applied",
        message="Proposed times applied to existing lyrics.",
    )
    return updated or job
