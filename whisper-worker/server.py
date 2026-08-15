#!/usr/bin/env python3
"""LAN Whisper alignment worker. Run this on the machine that has the model."""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from align import align_lines, is_nonsingable, is_section_header
from aligner import options as aligner_options
from aligner import preferred as preferred_aligner
from aligner import resolve as resolve_aligner

PORT = int(os.environ.get("PORT") or os.environ.get("WHISPER_PORT") or "8090")
HOST = os.environ.get("HOST") or os.environ.get("WHISPER_HOST") or "0.0.0.0"
TOKEN = (os.environ.get("WHISPER_TOKEN") or "").strip()

_busy = threading.Lock()
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def guess_language(lines: list) -> str | None:
    """Hint English or Japanese when the official lyrics are clearly one-sided."""
    latin = 0
    cjk = 0
    for raw in lines or []:
        text = raw.get("text") if isinstance(raw, dict) else str(raw)
        for ch in text or "":
            if ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
                latin += 1
            elif _CJK.match(ch):
                cjk += 1
    if latin + cjk < 24:
        return None
    if latin >= cjk * 2:
        return "en"
    if cjk >= latin * 2:
        return "ja"
    return None


def lyrics_prompt(lines: list) -> str:
    parts: list[str] = []
    for raw in lines or []:
        text = str(raw.get("text") if isinstance(raw, dict) else raw or "").strip()
        if not text or is_section_header(text) or is_nonsingable(text):
            continue
        parts.append(text)
    return "\n".join(parts)[:900]


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _authorized(handler: BaseHTTPRequestHandler) -> bool:
    if not TOKEN:
        return True
    got = handler.headers.get("Authorization") or ""
    return got == f"Bearer {TOKEN}"


def parse_multipart(handler: BaseHTTPRequestHandler) -> tuple[dict[str, str], dict[str, bytes]]:
    ctype = handler.headers.get("Content-Type") or ""
    m = re.search(r"boundary=([^;]+)", ctype, re.I)
    if "multipart/form-data" not in ctype.lower() or not m:
        raise ValueError("expected multipart/form-data")
    boundary = m.group(1).strip().strip('"')
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        raise ValueError("empty body")
    # 80 MB cap — extracted karaoke audio is a few MB
    if length > 80 * 1024 * 1024:
        raise ValueError("upload too large")
    body = handler.rfile.read(length)
    raw_parts = body.split(b"--" + boundary.encode("ascii", errors="ignore"))
    fields: dict[str, str] = {}
    files: dict[str, bytes] = {}
    for part in raw_parts:
        if not part or part in (b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        header_blob, sep, content = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        if content.endswith(b"\r\n"):
            content = content[:-2]
        headers = header_blob.decode("utf-8", errors="replace")
        name_m = re.search(r'name="([^"]+)"', headers)
        if not name_m:
            continue
        name = name_m.group(1)
        if re.search(r'filename="', headers):
            files[name] = content
        else:
            fields[name] = content.decode("utf-8", errors="replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] != "/v1/health":
            return json_response(self, 404, {"error": "not found"})
        if not _authorized(self):
            return json_response(self, 401, {"error": "unauthorized"})
        import whisperx_align

        info: dict = {"status": "unloaded", "model": "", "device": "", "error": None}
        try:
            import transcribe

            info = transcribe.status()
        except Exception as e:
            info["error"] = str(e)[:200]
        xinfo = whisperx_align.status()
        aligner = preferred_aligner()
        ready = (
            (aligner == "whisperx" and xinfo.get("available"))
            or info.get("status") == "ready"
        )
        return json_response(
            self,
            200,
            {
                "ok": bool(ready or aligner == "whisper"),
                "status": "ready" if ready else info.get("status"),
                "model": "whisperx-align" if aligner == "whisperx" else info.get("model"),
                "device": info.get("device") or xinfo.get("device"),
                "aligner": aligner,
                "whisperx": xinfo.get("available"),
                "whisperx_error": None if xinfo.get("available") else whisperx_align.missing_message(),
                "options": aligner_options(),
                "error": None if ready else info.get("error"),
            },
        )

    def do_POST(self) -> None:
        if self.path.split("?", 1)[0] != "/v1/align":
            return json_response(self, 404, {"error": "not found"})
        if not _authorized(self):
            return json_response(self, 401, {"error": "unauthorized"})
        if not _busy.acquire(blocking=False):
            return json_response(self, 429, {"error": "worker busy"})
        tmp_path = None
        try:
            fields, files = parse_multipart(self)
            audio = files.get("audio")
            if not audio:
                return json_response(self, 400, {"error": "audio file is required"})
            raw_lyrics = fields.get("lyrics")
            if raw_lyrics is None and files.get("lyrics") is not None:
                raw_lyrics = files["lyrics"].decode("utf-8", errors="replace")
            raw_lyrics = raw_lyrics if raw_lyrics is not None else "[]"
            try:
                lyrics = json.loads(raw_lyrics)
            except json.JSONDecodeError:
                return json_response(self, 400, {"error": "lyrics must be JSON"})
            if not isinstance(lyrics, list):
                return json_response(self, 400, {"error": "lyrics must be a JSON array"})
            if not lyrics:
                return json_response(self, 400, {"error": "lyrics list is empty"})
            language = (fields.get("language") or "").strip() or None
            if not language:
                language = guess_language(lyrics)

            import transcribe
            import whisperx_align

            prompt = lyrics_prompt(lyrics)
            req_aligner = (fields.get("aligner") or "").strip()
            req_model = (fields.get("model") or "").strip() or None
            aligner = resolve_aligner(req_aligner)
            sys.stderr.write(
                "align: %d lyric lines, %d audio bytes, lang=%s, aligner=%s model=%s\n"
                % (len(lyrics), len(audio), language or "auto", aligner, req_model or "-")
            )
            if len(audio) < 1000:
                return json_response(self, 400, {"error": f"audio too small ({len(audio)} bytes)"})
            suffix = ".wav" if audio.startswith(b"RIFF") else ".mp3"
            fd, tmp_path = tempfile.mkstemp(prefix="whisper-align-", suffix=suffix)
            os.close(fd)
            Path(tmp_path).write_bytes(audio)

            words: list = []
            duration = 0.0
            detected = language
            used = aligner
            if aligner == "whisperx":
                if not whisperx_align.available():
                    return json_response(
                        self,
                        422,
                        {"error": whisperx_align.missing_message()},
                    )
                try:
                    words, duration, detected = whisperx_align.align_official(
                        tmp_path, lyrics, language
                    )
                    sys.stderr.write(
                        "whisperx: %d words, duration=%.1fs\n" % (len(words), duration)
                    )
                except Exception as e:
                    sys.stderr.write("whisperx failed (%s); falling back to faster-whisper\n" % e)
                    used = "whisper"

            if used != "whisperx":
                words, duration, detected = transcribe.transcribe_words(
                    tmp_path, language=language, prompt=prompt, model=req_model
                )
            if not words:
                return json_response(
                    self,
                    422,
                    {
                        "error": (
                            "No word timestamps (0 words). "
                            "Audio may be unreadable on this PC. Karaoke now sends WAV; "
                            "restart both sides. If you still send MP3, install ffmpeg here."
                        )
                    },
                )
            result = align_lines(lyrics, words)
            info = transcribe.status()
            sys.stderr.write(
                "align done: aligner=%s words=%d matched=%d unmatched=%d\n"
                % (used, len(words), result["matched"], result["unmatched"])
            )
            how = result.get("method") or "match"
            if used == "whisperx":
                how = "whisperx+" + str(how)
            return json_response(
                self,
                200,
                {
                    "lines": result["lines"],
                    "meta": {
                        "model": "whisperx-align" if used == "whisperx" else info.get("model"),
                        "device": info.get("device") or whisperx_align.status().get("device"),
                        "aligner": used,
                        "matched": result["matched"],
                        "unmatched": result["unmatched"],
                        "method": how,
                        "duration": duration,
                        "language": detected or language,
                        "word_count": len(words),
                    },
                },
            )
        except ValueError as e:
            return json_response(self, 400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return json_response(self, 500, {"error": str(e)[:500]})
        finally:
            _busy.release()
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass


def _preload() -> None:
    import transcribe
    import whisperx_align

    aligner = preferred_aligner()
    if aligner == "whisperx":
        try:
            whisperx_align.preload("en")
            sys.stderr.write("WhisperX aligner ready: %s\n" % whisperx_align.status())
            return
        except Exception:
            traceback.print_exc()
            sys.stderr.write("WhisperX preload failed: %s\n" % whisperx_align.missing_message())
            sys.stderr.write("Falling back to faster-whisper (CTranslate2 still uses the GPU).\n")
    try:
        transcribe.load_model()
        sys.stderr.write("Whisper model ready: %s\n" % transcribe.status())
    except Exception:
        traceback.print_exc()
        sys.stderr.write("Model preload failed — /v1/align will retry on demand.\n")


def main() -> None:
    threading.Thread(target=_preload, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Whisper worker listening on http://{HOST}:{PORT}")
    print(f"  aligner: {preferred_aligner()}")
    print("  GET  /v1/health")
    print("  POST /v1/align   multipart: audio + lyrics JSON")
    if TOKEN:
        print("  Auth: Bearer token required")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
