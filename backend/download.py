"""MV downloads via yt-dlp only."""

from __future__ import annotations

import json
import os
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

# How many YouTube search hits to return for admin pick-list
SEARCH_DEFAULT_LIMIT = 10
SEARCH_MAX_LIMIT = 25

# Optional cookie paths (first existing wins) — helps when YouTube returns 429 / bot check
_COOKIE_CANDIDATES = [
    os.environ.get("YTDLP_COOKIES") or "",
    str(ROOT / "media" / "youtube.cookies.txt"),
    str(ROOT / "youtube.cookies.txt"),
    str(ROOT / "cookies.txt"),
]


def _is_url(s: str) -> bool:
    return bool(re.match(r"^https?://", s.strip(), re.I))


def _cookie_args() -> list[str]:
    """Return yt-dlp cookie flags if configured (file or browser)."""
    browser = (os.environ.get("YTDLP_COOKIES_FROM_BROWSER") or "").strip()
    if browser:
        # e.g. chrome, chromium, firefox, brave, edge
        return ["--cookies-from-browser", browser]

    for raw in _COOKIE_CANDIDATES:
        if not raw:
            continue
        p = Path(raw).expanduser()
        if p.is_file() and p.stat().st_size > 0:
            return ["--cookies", str(p)]
    return []


def _ytdlp_base_args(*, for_download: bool = False) -> list[str]:
    """
    Shared yt-dlp flags to reduce 429 / bot failures and recover politely.
    """
    args = [
        YT_DLP,
        "--no-playlist",
        # Retry aggressively on transient HTTP errors (incl. 429)
        "--retries",
        "15",
        "--fragment-retries",
        "15",
        "--extractor-retries",
        "5",
        "--retry-sleep",
        "http:exp=2:30:2",  # 2s, 4s, 8s… up to 30s between HTTP retries
        "--retry-sleep",
        "extractor:exp=1:15:2",
        # Small pause between requests to avoid hammering YouTube
        "--sleep-requests",
        "1",
        # Prefer clients that often work better under rate limits / bot checks
        "--extractor-args",
        "youtube:player_client=android,web;player_skip=webpage,configs",
    ]
    args.extend(_cookie_args())
    if for_download:
        args.extend(
            [
                "--sleep-interval",
                "1",
                "--max-sleep-interval",
                "3",
            ]
        )
    return args


def _friendly_ytdlp_error(text: str, code: int | None = None) -> str:
    """Map common yt-dlp failures to actionable admin messages."""
    low = (text or "").lower()
    if "429" in low or "too many requests" in low:
        return (
            "YouTube rate limit (HTTP 429). Wait 1–5 minutes and try again. "
            "If it keeps happening, export cookies: put a Netscape cookies file at "
            "media/youtube.cookies.txt, or set YTDLP_COOKIES_FROM_BROWSER=chromium "
            "(or chrome/firefox) and restart the server."
        )
    if "sign in to confirm" in low or "not a bot" in low or "confirm you're not a bot" in low:
        return (
            "YouTube bot check: sign-in cookies required. "
            "Export YouTube cookies to media/youtube.cookies.txt, or set "
            "YTDLP_COOKIES_FROM_BROWSER=chromium and restart. "
            "See https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies"
        )
    if "http error 403" in low or " 403" in low:
        return (
            "YouTube refused the download (HTTP 403). Try again later, or add cookies "
            "(media/youtube.cookies.txt or YTDLP_COOKIES_FROM_BROWSER)."
        )
    prefix = f"yt-dlp failed (exit {code}): " if code is not None else "yt-dlp failed: "
    snippet = " ".join((text or "").strip().split())[:400]
    return prefix + (snippet or "unknown error")


def search_youtube(query: str, limit: int = SEARCH_DEFAULT_LIMIT) -> list[dict]:
    """
    Search YouTube via yt-dlp (no download). Returns a list of candidates:
    {id, title, url, channel, duration, duration_string, thumbnail, view_count}
    """
    q = (query or "").strip()
    if not q:
        raise ValueError("search query is required")
    if _is_url(q):
        raise ValueError("query looks like a URL; use Download URL instead")

    n = max(1, min(int(limit or SEARCH_DEFAULT_LIMIT), SEARCH_MAX_LIMIT))
    target = f"ytsearch{n}:{q}"
    # Flat search: lighter than full extract; still uses shared retry/cookie args
    cmd = _ytdlp_base_args(for_download=False) + [
        "--flat-playlist",
        "--skip-download",
        "-j",
        "--no-warnings",
        # Drop no-playlist for search playlist results — ytsearch* is a pseudo-playlist
        target,
    ]
    # _ytdlp_base_args includes --no-playlist which breaks multi-result search
    cmd = [a for a in cmd if a != "--no-playlist"]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except FileNotFoundError as e:
        raise RuntimeError("yt-dlp not found. Install yt-dlp and ensure it is on PATH.") from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("YouTube search timed out") from e

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    combined = "\n".join(x for x in [out, err] if x)

    if proc.returncode != 0 and not out:
        raise RuntimeError(_friendly_ytdlp_error(combined or "search failed", proc.returncode))

    results: list[dict] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        vid = data.get("id") or ""
        url = (
            data.get("webpage_url")
            or data.get("url")
            or data.get("original_url")
            or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        )
        if not url and not vid:
            continue
        # Prefer canonical watch URL for download stability
        if vid and ("youtube.com" in url or "youtu.be" in url or not url.startswith("http")):
            url = f"https://www.youtube.com/watch?v={vid}"

        thumbs = data.get("thumbnails") or []
        thumb = ""
        if isinstance(thumbs, list) and thumbs:
            # Prefer mid-size, fall back to last
            thumb = (thumbs[min(1, len(thumbs) - 1)].get("url") if isinstance(thumbs[0], dict) else "") or ""
            if not thumb and isinstance(thumbs[-1], dict):
                thumb = thumbs[-1].get("url") or ""
        if not thumb and vid:
            thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"

        duration = data.get("duration")
        try:
            duration_f = float(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration_f = None

        results.append(
            {
                "id": vid,
                "title": data.get("title") or vid or "Untitled",
                "url": url,
                "channel": data.get("channel") or data.get("uploader") or "",
                "duration": duration_f,
                "duration_string": data.get("duration_string") or _format_duration(duration_f),
                "thumbnail": thumb,
                "view_count": data.get("view_count"),
            }
        )

    if not results and ("429" in combined.lower() or "too many requests" in combined.lower()):
        raise RuntimeError(_friendly_ytdlp_error(combined, proc.returncode))

    return results


def _format_duration(sec: float | None) -> str:
    if sec is None or sec < 0:
        return ""
    total = int(round(sec))
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def start_download(job_id: str, url_or_query: str) -> None:
    """Run yt-dlp in a background thread; update job status as it progresses."""
    t = threading.Thread(target=_run_download, args=(job_id, url_or_query), daemon=True)
    t.start()


def _run_download(job_id: str, url_or_query: str) -> None:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    cookie_note = " (with cookies)" if _cookie_args() else ""
    update_download_job(
        job_id,
        status="downloading",
        progress=0.0,
        message=f"Starting yt-dlp{cookie_note}…",
    )

    target = url_or_query.strip()
    if not _is_url(target):
        # yt-dlp ytsearch: for search terms
        target = f"ytsearch1:{target}"

    out_template = str(VIDEOS_DIR / f"{job_id}.%(ext)s")
    cmd = _ytdlp_base_args(for_download=True) + [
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
                # Surface 429 / bot messages live while still retrying
                if "429" in line or "Too Many Requests" in line:
                    update_download_job(
                        job_id,
                        message="YouTube rate limit — retrying… " + line[:120],
                    )
                elif "Sign in to confirm" in line or "not a bot" in line.lower():
                    update_download_job(job_id, message="YouTube bot check… " + line[:140])
                else:
                    update_download_job(job_id, message=line[:200])

        code = proc.wait()
        if code != 0:
            update_download_job(
                job_id,
                status="error",
                message=_friendly_ytdlp_error("\n".join(lines[-12:]), code),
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

        # Only probe metadata if title still looks like a job id (avoids extra YouTube hits → 429)
        needs_meta = (
            not title
            or title == file_path.stem
            or title.startswith("dl_")
            or not source_url
            or duration is None
        )
        if needs_meta:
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
        update_download_job(job_id, status="error", message=_friendly_ytdlp_error(str(e)))


def _parse_progress(line: str) -> float | None:
    # e.g. [download]  45.2% of ...
    m = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
    if m:
        return float(m.group(1))
    return None


def _probe_metadata(target: str) -> dict:
    if not target:
        return {}
    cmd = _ytdlp_base_args(for_download=False) + [
        "-j",
        "--skip-download",
        "--no-warnings",
        target,
    ]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=90)
        data = json.loads(out.splitlines()[0])
        return {
            "title": data.get("title"),
            "webpage_url": data.get("webpage_url") or data.get("original_url"),
            "duration": data.get("duration"),
        }
    except Exception:
        return {}
