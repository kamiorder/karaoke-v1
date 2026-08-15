#!/usr/bin/env python3
"""Simple local HTTP API + static file server for the karaoke system."""

from __future__ import annotations

import json
import mimetypes
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# Allow imports from this directory
sys.path.insert(0, str(Path(__file__).resolve().parent))

import library
from align import (
    apply_proposal,
    normalize_aligner,
    normalize_model,
    probe_worker,
    start_align,
    worker_configured,
)
from download import search_youtube, start_download
from lyrics import (
    GeniusError,
    apply_even_timing,
    fetch_lyrics,
    lines_from_plain_text,
    parse_lrc,
    search_genius,
)

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
MEDIA = library.MEDIA_DIR
VIDEOS = library.VIDEOS_DIR

PORT = 8765

# Client closed the connection mid-stream (seek, pause, tab close) — not a server bug.
_CLIENT_GONE = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict | list) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(body)
    except _CLIENT_GONE:
        pass


def read_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def serve_file(handler: BaseHTTPRequestHandler, path: Path) -> None:
    if not path.exists() or not path.is_file():
        handler.send_error(404, "Not found")
        return
    ctype, _ = mimetypes.guess_type(str(path))
    if not ctype:
        ctype = "application/octet-stream"
    size = path.stat().st_size
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(size))
        handler.send_header("Accept-Ranges", "bytes")
        handler.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(64 * 1024)
                if not chunk:
                    break
                handler.wfile.write(chunk)
    except _CLIENT_GONE:
        # Browser aborted download (normal for video)
        return


def serve_range(handler: BaseHTTPRequestHandler, path: Path) -> None:
    """Support Range requests for video seeking."""
    if not path.exists() or not path.is_file():
        handler.send_error(404, "Not found")
        return
    size = path.stat().st_size
    ctype, _ = mimetypes.guess_type(str(path))
    if not ctype:
        ctype = "application/octet-stream"
    range_header = handler.headers.get("Range")
    if not range_header:
        serve_file(handler, path)
        return
    # bytes=start-end
    try:
        units, rng = range_header.split("=", 1)
        if units.strip() != "bytes":
            serve_file(handler, path)
            return
        start_s, end_s = (rng.split("-", 1) + [""])[:2]
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
        end = min(end, size - 1)
        if start > end or start >= size:
            handler.send_response(416)
            handler.send_header("Content-Range", f"bytes */{size}")
            handler.end_headers()
            return
        length = end - start + 1
        handler.send_response(206)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        handler.send_header("Content-Length", str(length))
        handler.send_header("Accept-Ranges", "bytes")
        handler.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                remaining -= len(chunk)
    except _CLIENT_GONE:
        # Client seek/cancel during stream — expected, not an error
        return
    except (ValueError, IndexError):
        # Malformed Range header
        serve_file(handler, path)


def _safe_handle(handler: BaseHTTPRequestHandler, work) -> None:
    try:
        work()
    except _CLIENT_GONE:
        return
    except Exception as e:
        traceback.print_exc()
        try:
            json_response(handler, 500, {"error": str(e)})
        except _CLIENT_GONE:
            pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        _safe_handle(self, self._handle_get)

    def do_POST(self) -> None:
        _safe_handle(self, self._handle_post)

    def do_PUT(self) -> None:
        _safe_handle(self, self._handle_put)

    def do_DELETE(self) -> None:
        _safe_handle(self, self._handle_delete)

    def _handle_get(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return json_response(self, 200, {"ok": True, "whisper": probe_worker()})

        if path == "/api/videos":
            return json_response(self, 200, {"videos": library.list_videos()})

        if path == "/api/lyrics":
            return json_response(self, 200, {"lyrics": library.list_lyrics()})

        if path.startswith("/api/lyrics/") and path.endswith("/content"):
            lyrics_id = path[len("/api/lyrics/") : -len("/content")]
            content = library.load_lyrics_content(lyrics_id)
            if not content:
                return json_response(self, 404, {"error": "lyrics not found"})
            return json_response(self, 200, content)

        if path.startswith("/api/lyrics/"):
            lyrics_id = path[len("/api/lyrics/") :]
            meta = library.get_lyrics(lyrics_id)
            if not meta:
                return json_response(self, 404, {"error": "lyrics not found"})
            return json_response(self, 200, meta)

        if path == "/api/tracks":
            status = (qs.get("status") or [None])[0]
            tracks = library.list_tracks(status=status)
            # Enrich with video/lyrics labels for UI
            videos = {v["id"]: v for v in library.list_videos()}
            lyrics = {l["id"]: l for l in library.list_lyrics()}
            enriched = []
            for t in tracks:
                item = dict(t)
                v = videos.get(t.get("video_id") or "")
                ly = lyrics.get(t.get("lyrics_id") or "")
                item["video_title"] = v["title"] if v else None
                item["video_filename"] = v["filename"] if v else None
                item["lyrics_title"] = ly["title"] if ly else None
                item["lyrics_artist"] = ly["artist"] if ly else None
                enriched.append(item)
            return json_response(self, 200, {"tracks": enriched})

        if path.startswith("/api/tracks/"):
            rest = path[len("/api/tracks/") :]
            if rest.endswith("/playback"):
                track_id = rest[: -len("/playback")]
                return self._playback_payload(track_id)
            if rest.endswith("/align"):
                track_id = rest[: -len("/align")].strip("/")
                if not track_id or not library.get_track(track_id):
                    return json_response(self, 404, {"error": "track not found"})
                job = library.latest_align_job(track_id)
                if not job:
                    return json_response(self, 404, {"error": "no align job for track"})
                return json_response(self, 200, job)
            track = library.get_track(rest)
            if not track:
                return json_response(self, 404, {"error": "track not found"})
            return json_response(self, 200, track)

        if path.startswith("/api/align/"):
            job_id = path[len("/api/align/") :].strip("/")
            job = library.get_align_job(job_id)
            if not job:
                return json_response(self, 404, {"error": "align job not found"})
            return json_response(self, 200, job)

        if path == "/api/downloads":
            return json_response(self, 200, {"downloads": library.list_download_jobs()})

        if path.startswith("/api/downloads/"):
            job_id = path[len("/api/downloads/") :]
            job = library.get_download_job(job_id)
            if not job:
                return json_response(self, 404, {"error": "download job not found"})
            return json_response(self, 200, job)

        # Media files
        if path.startswith("/media/videos/"):
            name = path[len("/media/videos/") :]
            # prevent path traversal
            name = Path(name).name
            return serve_range(self, VIDEOS / name)

        # Static frontend
        if path == "/" or path == "":
            return serve_file(self, PUBLIC / "index.html")
        if path.startswith("/"):
            rel = path.lstrip("/")
            candidate = (PUBLIC / rel).resolve()
            if str(candidate).startswith(str(PUBLIC.resolve())) and candidate.is_file():
                return serve_file(self, candidate)

        json_response(self, 404, {"error": "not found"})

    def _playback_payload(self, track_id: str) -> None:
        track = library.get_track(track_id)
        if not track:
            return json_response(self, 404, {"error": "track not found"})
        # Users may only play completed tracks
        if track.get("status") != "completed":
            return json_response(self, 403, {"error": "track is not completed"})
        video = library.get_video(track["video_id"])
        content = library.load_lyrics_content(track["lyrics_id"])
        if not video or not content:
            return json_response(self, 400, {"error": "track missing video or lyrics data"})
        return json_response(
            self,
            200,
            {
                "track": track,
                "video": {
                    "id": video["id"],
                    "title": video["title"],
                    "url": f"/media/videos/{video['filename']}",
                    "duration": video.get("duration"),
                },
                "lyrics": {
                    "id": content["id"],
                    "title": content.get("title"),
                    "artist": content.get("artist"),
                    "lines": content.get("lines") or [],
                },
                "offset": track.get("offset", 0.0),
            },
        )

    def _handle_post(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        body = read_json(self)

        if path == "/api/download":
            url_or_query = (body.get("url_or_query") or body.get("url") or "").strip()
            if not url_or_query:
                return json_response(self, 400, {"error": "url_or_query is required"})
            job = library.add_download_job(url_or_query)
            start_download(job["id"], url_or_query)
            return json_response(self, 202, {"job": job})

        if path == "/api/youtube/search":
            query = (body.get("query") or body.get("q") or "").strip()
            if not query:
                return json_response(self, 400, {"error": "query is required"})
            try:
                limit = int(body.get("limit") or 10)
            except (TypeError, ValueError):
                limit = 10
            try:
                results = search_youtube(query, limit=limit)
            except ValueError as e:
                return json_response(self, 400, {"error": str(e)})
            except Exception as e:
                return json_response(self, 502, {"error": f"YouTube search failed: {e}"})
            return json_response(self, 200, {"query": query, "results": results})

        if path == "/api/lyrics/search":
            title = (body.get("title") or body.get("query") or body.get("q") or "").strip()
            artist = (body.get("artist") or "").strip()
            # Allow a single "query" field in title when artist empty
            try:
                limit = int(body.get("limit") or 10)
            except (TypeError, ValueError):
                limit = 10
            try:
                results = search_genius(title=title, artist=artist, limit=limit)
            except GeniusError as e:
                return json_response(self, 400, {"error": str(e)})
            except Exception as e:
                return json_response(self, 502, {"error": f"Genius search failed: {e}"})
            return json_response(
                self,
                200,
                {"title": title, "artist": artist, "results": results},
            )

        if path == "/api/lyrics/fetch":
            title = (body.get("title") or "").strip()
            artist = (body.get("artist") or "").strip()
            url = (body.get("url") or "").strip()
            try:
                result = fetch_lyrics(title=title, artist=artist, url=url)
            except GeniusError as e:
                return json_response(self, 400, {"error": str(e)})
            except Exception as e:
                return json_response(self, 502, {"error": f"Genius fetch failed: {e}"})
            meta = library.add_lyrics(
                title=result["title"],
                artist=result["artist"],
                lines=result["lines"],
                source_url=result["source_url"],
                raw_text=result["raw_text"],
            )
            return json_response(self, 201, {"lyrics": meta, "preview_lines": result["lines"][:20]})

        if path.startswith("/api/align/") and path.endswith("/apply"):
            job_id = path[len("/api/align/") : -len("/apply")].strip("/")
            if not job_id or "/" in job_id:
                return json_response(self, 400, {"error": "invalid job id"})
            try:
                job = apply_proposal(job_id)
            except ValueError as e:
                return json_response(self, 400, {"error": str(e)})
            return json_response(self, 200, {"job": job})

        if path.startswith("/api/tracks/") and path.endswith("/align"):
            track_id = path[len("/api/tracks/") : -len("/align")].strip("/")
            if not track_id or "/" in track_id:
                return json_response(self, 400, {"error": "invalid track id"})
            track = library.get_track(track_id)
            if not track:
                return json_response(self, 404, {"error": "track not found"})
            if not worker_configured():
                return json_response(
                    self,
                    503,
                    {
                        "error": "WHISPER_URL is not set. Start the worker on the other PC and export WHISPER_URL."
                    },
                )
            active = library.active_align_job(track_id)
            if active:
                return json_response(self, 202, {"job": active})
            aligner = normalize_aligner(body.get("aligner"))
            model = normalize_model(body.get("model"))
            if body.get("aligner") and aligner is None:
                return json_response(self, 400, {"error": "unknown aligner"})
            if body.get("model") and model is None:
                return json_response(self, 400, {"error": "unknown Whisper model"})
            job = library.add_align_job(track_id)
            start_align(job["id"], track_id, aligner=aligner, model=model)
            return json_response(self, 202, {"job": job})

        if path == "/api/tracks":
            video_id = (body.get("video_id") or "").strip()
            lyrics_id = (body.get("lyrics_id") or "").strip()
            title = (body.get("title") or "").strip()
            artist = (body.get("artist") or "").strip()
            offset = float(body.get("offset") or 0)
            if not video_id or not lyrics_id:
                return json_response(self, 400, {"error": "video_id and lyrics_id are required"})
            video = library.get_video(video_id)
            ly = library.get_lyrics(lyrics_id)
            if not video:
                return json_response(self, 400, {"error": "video not found"})
            if not ly:
                return json_response(self, 400, {"error": "lyrics not found"})
            if not title:
                title = ly.get("title") or video.get("title") or "Untitled"
            if not artist:
                artist = ly.get("artist") or ""
            # Ensure basic timing exists for overlay: if untimed, apply even spacing
            content = library.load_lyrics_content(lyrics_id)
            if content and not any(l.get("time") is not None for l in content.get("lines", [])):
                duration = video.get("duration") or 180.0
                timed = apply_even_timing(content["lines"], float(duration), start=5.0)
                library.update_lyrics(lyrics_id, lines=timed)
            track = library.create_track(
                title=title,
                artist=artist,
                video_id=video_id,
                lyrics_id=lyrics_id,
                offset=offset,
                status="draft",
            )
            return json_response(self, 201, {"track": track})

        json_response(self, 404, {"error": "not found"})

    def _handle_put(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        body = read_json(self)

        if path.startswith("/api/lyrics/"):
            lyrics_id = path[len("/api/lyrics/") :]
            meta = library.get_lyrics(lyrics_id)
            if not meta:
                return json_response(self, 404, {"error": "lyrics not found"})
            lines = body.get("lines")
            raw_text = body.get("raw_text")
            title = body.get("title")
            artist = body.get("artist")
            if raw_text is not None and lines is None:
                # Allow pasting LRC or plain text
                text = str(raw_text)
                if "[" in text and "]" in text and re_has_lrc(text):
                    lines = parse_lrc(text)
                else:
                    lines = lines_from_plain_text(text)
            updated = library.update_lyrics(
                lyrics_id,
                lines=lines,
                title=title,
                artist=artist,
                raw_text=raw_text,
            )
            return json_response(self, 200, {"lyrics": updated})

        if path.startswith("/api/tracks/"):
            track_id = path[len("/api/tracks/") :]
            track = library.get_track(track_id)
            if not track:
                return json_response(self, 404, {"error": "track not found"})
            try:
                # Validate complete: need video + lyrics and optionally accept sync
                if body.get("status") == "completed":
                    if not track.get("video_id") or not track.get("lyrics_id"):
                        return json_response(
                            self, 400, {"error": "Cannot complete: missing video or lyrics"}
                        )
                    # Basic sync accepted if offset is present (default 0 is fine)
                    if "offset" not in body and track.get("offset") is None:
                        body["offset"] = 0.0
                updated = library.update_track(
                    track_id,
                    title=body.get("title"),
                    artist=body.get("artist"),
                    video_id=body.get("video_id"),
                    lyrics_id=body.get("lyrics_id"),
                    offset=body.get("offset"),
                    status=body.get("status"),
                )
            except ValueError as e:
                return json_response(self, 400, {"error": str(e)})
            return json_response(self, 200, {"track": updated})

        json_response(self, 404, {"error": "not found"})

    def _handle_delete(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path.startswith("/api/tracks/"):
            track_id = path[len("/api/tracks/") :].strip("/")
            if not track_id or "/" in track_id:
                return json_response(self, 400, {"error": "invalid track id"})
            if not library.get_track(track_id):
                return json_response(self, 404, {"error": "track not found"})
            ok = library.delete_track(track_id)
            if not ok:
                return json_response(self, 404, {"error": "track not found"})
            return json_response(self, 200, {"ok": True, "id": track_id})

        if path.startswith("/api/videos/"):
            video_id = path[len("/api/videos/") :].strip("/")
            if not video_id or "/" in video_id:
                return json_response(self, 400, {"error": "invalid video id"})
            result = library.delete_video(video_id)
            if not result:
                return json_response(self, 404, {"error": "video not found"})
            return json_response(self, 200, {"ok": True, **result})

        if path.startswith("/api/lyrics/"):
            lyrics_id = path[len("/api/lyrics/") :].strip("/")
            if not lyrics_id or "/" in lyrics_id or lyrics_id.endswith("content"):
                return json_response(self, 400, {"error": "invalid lyrics id"})
            result = library.delete_lyrics(lyrics_id)
            if not result:
                return json_response(self, 404, {"error": "lyrics not found"})
            return json_response(self, 200, {"ok": True, **result})

        json_response(self, 404, {"error": "not found"})


def re_has_lrc(text: str) -> bool:
    import re

    return bool(re.search(r"\[\d{1,2}:\d{2}", text))


def main() -> None:
    library.ensure_dirs()
    PUBLIC.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Karaoke server running at http://127.0.0.1:{PORT}")
    print(f"  Admin: http://127.0.0.1:{PORT}/admin.html")
    print(f"  User:  http://127.0.0.1:{PORT}/user.html")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
