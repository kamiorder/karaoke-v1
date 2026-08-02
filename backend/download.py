"""MV downloads via yt-dlp only."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from pathlib import Path

from library import ROOT, VIDEOS_DIR, add_video, update_download_job


def _resolve_yt_dlp() -> str:
    """Prefer project venv yt-dlp (newer), then PATH."""
    candidates = [
        ROOT / ".venv" / "bin" / "yt-dlp",
        Path(shutil.which("yt-dlp") or ""),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    return "yt-dlp"


YT_DLP = _resolve_yt_dlp()


def _is_url(s: str) -> bool:
    return bool(re.match(r"^https?://", s.strip(), re.I))


def start_download(job_id: str, url_or_query: str) -> None:
    """Run yt-dlp in a background thread; update job status as it progresses."""
    t = threading.Thread(target=_run_download, args=(job_id, url_or_query), daemon=True)
    t.start()


def _run_download(job_id: str, url_or_query: str) -> None:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    update_download_job(job_id, status="downloading", progress=0.0, message="Starting yt-dlp…")

    target = url_or_query.strip()
    if not _is_url(target):
        # yt-dlp ytsearch: for search terms
        target = f"ytsearch1:{target}"

    out_template = str(VIDEOS_DIR / f"{job_id}.%(ext)s")
    cmd = [
        YT_DLP,
        "--no-playlist",
        "-f",
        "bv*[height<=1080]+ba/b[height<=1080]/b",
        "--merge-output-format",
        "mp4",
        "-o",
        out_template,
        "--newline",
        "--progress",
        "--print",
        "after_move:filepath",
        "--print",
        "after_move:title",
        "--print",
        "after_move:webpage_url",
        "--print",
        "after_move:duration",
        target,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        lines: list[str] = []
        for line in proc.stdout:
            line = line.rstrip()
            lines.append(line)
            pct = _parse_progress(line)
            if pct is not None:
                update_download_job(
                    job_id,
                    status="downloading",
                    progress=pct,
                    message=line[:200],
                )
            elif line:
                update_download_job(job_id, message=line[:200])

        code = proc.wait()
        if code != 0:
            update_download_job(
                job_id,
                status="error",
                message=f"yt-dlp failed (exit {code}): " + "\n".join(lines[-8:])[:500],
            )
            return

        # Find output file: job_id.*
        matches = sorted(VIDEOS_DIR.glob(f"{job_id}.*"))
        # Prefer mp4
        file_path: Path | None = None
        for m in matches:
            if m.suffix.lower() in (".mp4", ".webm", ".mkv", ".mov"):
                file_path = m
                break
        if not file_path and matches:
            file_path = matches[0]

        if not file_path or not file_path.exists():
            update_download_job(job_id, status="error", message="Download finished but file not found")
            return

        title = file_path.stem
        source_url = url_or_query if _is_url(url_or_query) else ""
        duration = None
        # yt-dlp --print after_move lines are typically the last few non-progress lines
        print_lines = [ln for ln in lines if ln and not ln.startswith("[") and "Downloading" not in ln]
        # Heuristic: last prints may be filepath, title, url, duration
        if len(print_lines) >= 2:
            maybe_title = print_lines[-3] if len(print_lines) >= 3 else print_lines[-1]
            if maybe_title and not maybe_title.startswith("/") and "http" not in maybe_title:
                title = maybe_title
            for ln in reversed(print_lines):
                if ln.startswith("http"):
                    source_url = ln
                    break
            for ln in reversed(print_lines):
                try:
                    duration = float(ln)
                    break
                except ValueError:
                    continue

        # Use metadata from yt-dlp --dump-json as a safer fallback for title
        try:
            meta = _probe_metadata(target if _is_url(url_or_query) else source_url or target)
            if meta.get("title"):
                title = meta["title"]
            if meta.get("webpage_url"):
                source_url = meta["webpage_url"]
            if meta.get("duration") is not None:
                duration = meta["duration"]
        except Exception:
            pass

        video = add_video(
            title=title,
            filename=file_path.name,
            source_url=source_url,
            duration=duration,
        )
        update_download_job(
            job_id,
            status="done",
            progress=100.0,
            message=f"Downloaded: {title}",
            video_id=video["id"],
        )
    except FileNotFoundError:
        update_download_job(
            job_id,
            status="error",
            message="yt-dlp not found. Install yt-dlp and ensure it is on PATH.",
        )
    except Exception as e:
        update_download_job(job_id, status="error", message=str(e)[:500])


def _parse_progress(line: str) -> float | None:
    # e.g. [download]  45.2% of ...
    m = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
    if m:
        return float(m.group(1))
    return None


def _probe_metadata(target: str) -> dict:
    if not target:
        return {}
    cmd = [YT_DLP, "--no-playlist", "-j", "--skip-download", target]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=60)
        import json

        data = json.loads(out.splitlines()[0])
        return {
            "title": data.get("title"),
            "webpage_url": data.get("webpage_url") or data.get("original_url"),
            "duration": data.get("duration"),
        }
    except Exception:
        return {}
