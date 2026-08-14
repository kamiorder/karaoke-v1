#!/usr/bin/env python3
"""Smoke tests against a running karaoke server (http://127.0.0.1:8765)."""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8765"


def req(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"error": raw}
        return e.code, payload


def ok(cond: bool, msg: str) -> None:
    if cond:
        print(f"  PASS  {msg}")
    else:
        print(f"  FAIL  {msg}")
        raise SystemExit(1)


def main() -> None:
    print("Smoke tests…")
    code, health = req("GET", "/api/health")
    ok(code == 200 and health.get("ok"), "health")
    ok(isinstance(health.get("whisper"), dict), "health reports whisper worker")

    # User list starts with only completed (may be empty)
    code, data = req("GET", "/api/tracks?status=completed")
    ok(code == 200 and "tracks" in data, "user completed tracks endpoint")
    for t in data["tracks"]:
        ok(t.get("status") == "completed", "completed filter only returns completed")

    # Create fake video entry by writing a tiny file + library (via API we need download)
    # For offline unit path: test lyrics fetch if network works
    print("Fetching lyrics from Genius (network)…")
    code, lyr = req(
        "POST",
        "/api/lyrics/fetch",
        {"title": "Never Gonna Give You Up", "artist": "Rick Astley"},
    )
    if code >= 400:
        print(f"  WARN  Genius fetch skipped/failed: {lyr}")
    else:
        ok(code == 201 and lyr["lyrics"]["line_count"] > 5, "Genius lyrics fetched")
        lyrics_id = lyr["lyrics"]["id"]
        code, content = req("GET", f"/api/lyrics/{lyrics_id}/content")
        ok(code == 200 and len(content.get("lines", [])) > 0, "lyrics content loadable")
        # Edit lyrics
        code, updated = req(
            "PUT",
            f"/api/lyrics/{lyrics_id}",
            {"raw_text": "Line one\nLine two\n[Chorus]\nLine three"},
        )
        ok(code == 200 and updated["lyrics"]["line_count"] == 4, "lyrics editable")

    # Download a short video (network + yt-dlp)
    print("Downloading short MV via yt-dlp (network)…")
    code, job_resp = req(
        "POST",
        "/api/download",
        {"url_or_query": "https://www.youtube.com/watch?v=jNQXAC9IVRw"},  # Me at the zoo (short)
    )
    ok(code == 202 and job_resp.get("job", {}).get("id"), "download job accepted")
    job_id = job_resp["job"]["id"]
    video_id = None
    for _ in range(120):
        code, job = req("GET", f"/api/downloads/{job_id}")
        ok(code == 200, "download status readable")
        if job.get("status") == "done":
            video_id = job.get("video_id")
            break
        if job.get("status") == "error":
            print(f"  FAIL  download error: {job.get('message')}")
            raise SystemExit(1)
        time.sleep(2)
    ok(bool(video_id), "yt-dlp download completed with video_id")

    code, vids = req("GET", "/api/videos")
    ok(code == 200 and any(v["id"] == video_id for v in vids["videos"]), "video in library")

    # Need lyrics for match
    code, lyr2 = req("POST", "/api/lyrics/fetch", {"title": "Me at the zoo", "artist": "jawed"})
    if code >= 400:
        # create from plain text via fetch fail fallback: use previous lyrics or manual
        code, all_lyr = req("GET", "/api/lyrics")
        if not all_lyr.get("lyrics"):
            # inject via another fetch
            code, lyr2 = req(
                "POST",
                "/api/lyrics/fetch",
                {"url": "https://genius.com/Rick-astley-never-gonna-give-you-up-lyrics"},
            )
        else:
            lyrics_id = all_lyr["lyrics"][0]["id"]
            lyr2 = {"lyrics": {"id": lyrics_id, "title": all_lyr["lyrics"][0]["title"], "artist": all_lyr["lyrics"][0]["artist"]}}
            code = 201
    ok(code < 400, "have lyrics for matching")
    lyrics_id = lyr2["lyrics"]["id"]

    code, tr = req(
        "POST",
        "/api/tracks",
        {
            "video_id": video_id,
            "lyrics_id": lyrics_id,
            "title": "Smoke Test Track",
            "artist": "Test",
            "offset": 0,
        },
    )
    ok(code == 201 and tr["track"]["status"] == "draft", "draft track created")
    track_id = tr["track"]["id"]

    # Draft must NOT appear for users
    code, user_tracks = req("GET", "/api/tracks?status=completed")
    ok(all(t["id"] != track_id for t in user_tracks["tracks"]), "draft not visible to users")

    # Whisper align: optional worker. Unconfigured → 503. Configured → job accepted (do not wait on GPU).
    code, align_resp = req("POST", f"/api/tracks/{track_id}/align", {})
    whisper = health.get("whisper") or {}
    if not whisper.get("configured"):
        ok(code == 503, "align rejected when WHISPER_URL is unset")
    else:
        ok(code == 202 and align_resp.get("job", {}).get("id"), "align job accepted")
        job_id = align_resp["job"]["id"]
        code, job = req("GET", f"/api/align/{job_id}")
        ok(code == 200 and job.get("id") == job_id, "align job readable")
    code, missing = req("GET", "/api/align/al_doesnotexist")
    ok(code == 404, "unknown align job is 404")

    # Playback of draft forbidden
    code, _ = req("GET", f"/api/tracks/{track_id}/playback")
    ok(code == 403, "draft playback forbidden")

    # Complete
    code, done = req("PUT", f"/api/tracks/{track_id}", {"status": "completed", "offset": 1.5})
    ok(code == 200 and done["track"]["status"] == "completed", "track completed")

    code, user_tracks = req("GET", "/api/tracks?status=completed")
    ok(any(t["id"] == track_id for t in user_tracks["tracks"]), "completed visible to users")

    code, playback = req("GET", f"/api/tracks/{track_id}/playback")
    ok(
        code == 200
        and playback["video"]["url"].startswith("/media/videos/")
        and len(playback["lyrics"]["lines"]) > 0,
        "playback payload ready",
    )
    ok(playback["offset"] == 1.5, "offset preserved")

    print("All smoke tests passed.")


if __name__ == "__main__":
    main()
