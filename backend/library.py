"""Local library / metadata management for the karaoke system.

Storage: SQLite at media/library.db (source of truth).
Video binaries remain on disk under media/videos/.
On first start, existing media/library.json (+ media/lyrics/*.json) is imported if the DB is empty.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MEDIA_DIR = ROOT / "media"
VIDEOS_DIR = MEDIA_DIR / "videos"
LYRICS_DIR = MEDIA_DIR / "lyrics"
TMP_DIR = MEDIA_DIR / "tmp"
LIBRARY_PATH = MEDIA_DIR / "library.json"  # legacy JSON (migration source only)
DB_PATH = MEDIA_DIR / "library.db"

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


def _connect() -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    _conn = conn
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS videos (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            source_url TEXT NOT NULL DEFAULT '',
            duration REAL,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lyrics (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            filename TEXT NOT NULL DEFAULT '',
            line_count INTEGER NOT NULL DEFAULT 0,
            has_timing INTEGER NOT NULL DEFAULT 0,
            lines_json TEXT NOT NULL DEFAULT '[]',
            raw_text TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tracks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT '',
            video_id TEXT NOT NULL,
            lyrics_id TEXT NOT NULL,
            offset REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'draft',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            FOREIGN KEY (video_id) REFERENCES videos(id),
            FOREIGN KEY (lyrics_id) REFERENCES lyrics(id)
        );

        CREATE TABLE IF NOT EXISTS downloads (
            id TEXT PRIMARY KEY,
            url_or_query TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            progress REAL NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            video_id TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS align_jobs (
            id TEXT PRIMARY KEY,
            track_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            progress REAL NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            matched INTEGER,
            unmatched INTEGER,
            proposed_json TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_tracks_status ON tracks(status);
        CREATE INDEX IF NOT EXISTS idx_tracks_video ON tracks(video_id);
        CREATE INDEX IF NOT EXISTS idx_tracks_lyrics ON tracks(lyrics_id);
        CREATE INDEX IF NOT EXISTS idx_downloads_status ON downloads(status);
        CREATE INDEX IF NOT EXISTS idx_align_jobs_track ON align_jobs(track_id);
        CREATE INDEX IF NOT EXISTS idx_align_jobs_status ON align_jobs(status);

        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    cols = {
        row[1]
        for row in conn.execute("PRAGMA table_info(align_jobs)").fetchall()
    }
    if "proposed_json" not in cols:
        conn.execute("ALTER TABLE align_jobs ADD COLUMN proposed_json TEXT")
    conn.commit()


def _table_count(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
    return int(row["c"] if row else 0)


def _db_is_empty(conn: sqlite3.Connection) -> bool:
    return (
        _table_count(conn, "videos") == 0
        and _table_count(conn, "lyrics") == 0
        and _table_count(conn, "tracks") == 0
        and _table_count(conn, "downloads") == 0
    )


def _migrate_from_json(conn: sqlite3.Connection) -> bool:
    """Import legacy library.json + lyrics files. Idempotent via INSERT OR IGNORE."""
    if not LIBRARY_PATH.is_file():
        return False
    try:
        with open(LIBRARY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False

    videos = data.get("videos") or []
    lyrics_meta = data.get("lyrics") or []
    tracks = data.get("tracks") or []
    downloads = data.get("downloads") or []

    # Allow orphan track links during import of messy legacy data
    conn.execute("PRAGMA foreign_keys = OFF")
    with conn:
        for v in videos:
            conn.execute(
                """
                INSERT OR IGNORE INTO videos (id, title, filename, source_url, duration, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    v.get("id"),
                    v.get("title") or "Untitled",
                    v.get("filename") or "",
                    v.get("source_url") or "",
                    v.get("duration"),
                    float(v.get("created_at") or time.time()),
                ),
            )

        for meta in lyrics_meta:
            lid = meta.get("id")
            if not lid:
                continue
            lines: list = []
            raw_text = ""
            title = meta.get("title") or "Unknown Title"
            artist = meta.get("artist") or ""
            source_url = meta.get("source_url") or ""
            filename = meta.get("filename") or f"{lid}.json"
            created_at = float(meta.get("created_at") or time.time())

            content_path = LYRICS_DIR / Path(filename).name
            if content_path.is_file():
                try:
                    with open(content_path, "r", encoding="utf-8") as f:
                        payload = json.load(f)
                    lines = payload.get("lines") or []
                    raw_text = payload.get("raw_text") or ""
                    title = payload.get("title") or title
                    artist = payload.get("artist") or artist
                    source_url = payload.get("source_url") or source_url
                except (OSError, json.JSONDecodeError):
                    pass

            line_count = int(meta.get("line_count") if meta.get("line_count") is not None else len(lines))
            has_timing = 1 if (
                meta.get("has_timing")
                if "has_timing" in meta
                else any(isinstance(l, dict) and l.get("time") is not None for l in lines)
            ) else 0

            conn.execute(
                """
                INSERT OR IGNORE INTO lyrics (
                    id, title, artist, source_url, filename, line_count, has_timing,
                    lines_json, raw_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lid,
                    title,
                    artist,
                    source_url,
                    filename,
                    line_count,
                    has_timing,
                    json.dumps(lines, ensure_ascii=False),
                    raw_text,
                    created_at,
                ),
            )

        for t in tracks:
            tid = t.get("id")
            if not tid:
                continue
            status = t.get("status") or "draft"
            if status not in ("draft", "completed"):
                status = "draft"
            conn.execute(
                """
                INSERT OR IGNORE INTO tracks (
                    id, title, artist, video_id, lyrics_id, offset, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    t.get("title") or "Untitled",
                    t.get("artist") or "",
                    t.get("video_id") or "",
                    t.get("lyrics_id") or "",
                    float(t.get("offset") or 0),
                    status,
                    float(t.get("created_at") or time.time()),
                    float(t.get("updated_at") or t.get("created_at") or time.time()),
                ),
            )

        for j in downloads:
            jid = j.get("id")
            if not jid:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO downloads (
                    id, url_or_query, status, progress, message, video_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    jid,
                    j.get("url_or_query") or "",
                    j.get("status") or "queued",
                    float(j.get("progress") or 0),
                    j.get("message") or "",
                    j.get("video_id"),
                    float(j.get("created_at") or time.time()),
                    float(j.get("updated_at") or j.get("created_at") or time.time()),
                ),
            )

        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated_from_json', ?)",
            (str(time.time()),),
        )

    conn.execute("PRAGMA foreign_keys = ON")

    # Rename legacy JSON so it is not treated as live store
    bak = LIBRARY_PATH.with_suffix(".json.bak")
    try:
        if LIBRARY_PATH.is_file():
            if bak.exists():
                bak.unlink()
            LIBRARY_PATH.rename(bak)
    except OSError:
        pass
    return True


def ensure_dirs() -> None:
    """Create media dirs, open DB, init schema, migrate JSON once if DB empty."""
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    LYRICS_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        conn = _connect()
        _init_schema(conn)
        if _db_is_empty(conn) and LIBRARY_PATH.is_file():
            _migrate_from_json(conn)


def _video_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "filename": row["filename"],
        "source_url": row["source_url"] or "",
        "duration": row["duration"],
        "created_at": row["created_at"],
    }


def _lyrics_meta_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "artist": row["artist"] or "",
        "filename": row["filename"] or f"{row['id']}.json",
        "source_url": row["source_url"] or "",
        "line_count": int(row["line_count"] or 0),
        "has_timing": bool(row["has_timing"]),
        "created_at": row["created_at"],
    }


def _track_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "artist": row["artist"] or "",
        "video_id": row["video_id"],
        "lyrics_id": row["lyrics_id"],
        "offset": float(row["offset"] or 0),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _download_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "url_or_query": row["url_or_query"],
        "status": row["status"],
        "progress": float(row["progress"] or 0),
        "message": row["message"] or "",
        "video_id": row["video_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# --- Videos ---

def list_videos() -> list[dict]:
    with _lock:
        conn = _connect()
        rows = conn.execute("SELECT * FROM videos ORDER BY created_at ASC").fetchall()
        return [_video_row(r) for r in rows]  # type: ignore[misc]


def get_video(video_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return _video_row(row)


def add_video(title: str, filename: str, source_url: str = "", duration: float | None = None) -> dict:
    video = {
        "id": new_id("vid_"),
        "title": title,
        "filename": filename,
        "source_url": source_url,
        "duration": duration,
        "created_at": time.time(),
    }
    with _lock:
        conn = _connect()
        with conn:
            conn.execute(
                """
                INSERT INTO videos (id, title, filename, source_url, duration, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    video["id"],
                    video["title"],
                    video["filename"],
                    video["source_url"],
                    video["duration"],
                    video["created_at"],
                ),
            )
    return video


def delete_video(video_id: str) -> dict | None:
    """Remove a video from the library and delete its file. Also removes tracks that used it."""
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        if not row:
            return None
        video = _video_row(row)
        assert video is not None
        track_rows = conn.execute(
            "SELECT id FROM tracks WHERE video_id = ?", (video_id,)
        ).fetchall()
        removed_tracks = [r["id"] for r in track_rows]
        with conn:
            if removed_tracks:
                conn.executemany(
                    "DELETE FROM align_jobs WHERE track_id = ?",
                    [(tid,) for tid in removed_tracks],
                )
            conn.execute("DELETE FROM tracks WHERE video_id = ?", (video_id,))
            conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))

    filename = video.get("filename") or ""
    if filename:
        path = VIDEOS_DIR / Path(filename).name
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass
    return {"id": video_id, "removed_tracks": removed_tracks}


# --- Lyrics ---

def list_lyrics() -> list[dict]:
    with _lock:
        conn = _connect()
        rows = conn.execute("SELECT * FROM lyrics ORDER BY created_at ASC").fetchall()
        return [_lyrics_meta_row(r) for r in rows]  # type: ignore[misc]


def get_lyrics(lyrics_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM lyrics WHERE id = ?", (lyrics_id,)).fetchone()
        return _lyrics_meta_row(row)


def add_lyrics(
    title: str,
    artist: str,
    lines: list[dict],
    source_url: str = "",
    raw_text: str = "",
) -> dict:
    """lines: [{time: float|None, text: str}, ...] — content stored in SQLite."""
    lyrics_id = new_id("lyr_")
    filename = f"{lyrics_id}.json"
    has_timing = any(l.get("time") is not None for l in lines)
    created_at = time.time()
    meta = {
        "id": lyrics_id,
        "title": title,
        "artist": artist,
        "filename": filename,
        "source_url": source_url,
        "line_count": len(lines),
        "has_timing": has_timing,
        "created_at": created_at,
    }
    with _lock:
        conn = _connect()
        with conn:
            conn.execute(
                """
                INSERT INTO lyrics (
                    id, title, artist, source_url, filename, line_count, has_timing,
                    lines_json, raw_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lyrics_id,
                    title,
                    artist,
                    source_url,
                    filename,
                    len(lines),
                    1 if has_timing else 0,
                    json.dumps(lines, ensure_ascii=False),
                    raw_text or "",
                    created_at,
                ),
            )
    return meta


def update_lyrics(
    lyrics_id: str,
    *,
    lines: list[dict] | None = None,
    title: str | None = None,
    artist: str | None = None,
    raw_text: str | None = None,
) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM lyrics WHERE id = ?", (lyrics_id,)).fetchone()
        if not row:
            return None

        new_title = title if title is not None else row["title"]
        new_artist = artist if artist is not None else row["artist"]
        new_raw = raw_text if raw_text is not None else row["raw_text"]
        if lines is not None:
            from cues import apply_cues

            new_lines = apply_cues(lines)
            line_count = len(new_lines)
            has_timing = 1 if any(l.get("time") is not None for l in new_lines) else 0
            lines_json = json.dumps(new_lines, ensure_ascii=False)
        else:
            line_count = row["line_count"]
            has_timing = row["has_timing"]
            lines_json = row["lines_json"]

        with conn:
            conn.execute(
                """
                UPDATE lyrics SET
                    title = ?, artist = ?, raw_text = ?,
                    line_count = ?, has_timing = ?, lines_json = ?
                WHERE id = ?
                """,
                (
                    new_title,
                    new_artist,
                    new_raw,
                    line_count,
                    has_timing,
                    lines_json,
                    lyrics_id,
                ),
            )
        out = conn.execute("SELECT * FROM lyrics WHERE id = ?", (lyrics_id,)).fetchone()
        return _lyrics_meta_row(out)


def load_lyrics_content(lyrics_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM lyrics WHERE id = ?", (lyrics_id,)).fetchone()
        if not row:
            return None
        try:
            lines = json.loads(row["lines_json"] or "[]")
        except json.JSONDecodeError:
            lines = []
        from cues import apply_cues

        return {
            "id": row["id"],
            "title": row["title"],
            "artist": row["artist"] or "",
            "source_url": row["source_url"] or "",
            "lines": apply_cues(lines),
            "raw_text": row["raw_text"] or "",
        }


def delete_lyrics(lyrics_id: str) -> dict | None:
    """Remove lyrics from DB (and leftover file if any). Also removes tracks that used it."""
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM lyrics WHERE id = ?", (lyrics_id,)).fetchone()
        if not row:
            return None
        meta = _lyrics_meta_row(row)
        assert meta is not None
        track_rows = conn.execute(
            "SELECT id FROM tracks WHERE lyrics_id = ?", (lyrics_id,)
        ).fetchall()
        removed_tracks = [r["id"] for r in track_rows]
        with conn:
            if removed_tracks:
                conn.executemany(
                    "DELETE FROM align_jobs WHERE track_id = ?",
                    [(tid,) for tid in removed_tracks],
                )
            conn.execute("DELETE FROM tracks WHERE lyrics_id = ?", (lyrics_id,))
            conn.execute("DELETE FROM lyrics WHERE id = ?", (lyrics_id,))

    filename = meta.get("filename") or f"{lyrics_id}.json"
    path = LYRICS_DIR / Path(filename).name
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass
    return {"id": lyrics_id, "removed_tracks": removed_tracks}


# --- Tracks ---

def list_tracks(status: str | None = None) -> list[dict]:
    with _lock:
        conn = _connect()
        if status:
            rows = conn.execute(
                "SELECT * FROM tracks WHERE status = ? ORDER BY created_at ASC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tracks ORDER BY created_at ASC").fetchall()
        return [_track_row(r) for r in rows]  # type: ignore[misc]


def get_track(track_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return _track_row(row)


def create_track(
    title: str,
    artist: str,
    video_id: str,
    lyrics_id: str,
    offset: float = 0.0,
    status: str = "draft",
) -> dict:
    now = time.time()
    track = {
        "id": new_id("trk_"),
        "title": title,
        "artist": artist,
        "video_id": video_id,
        "lyrics_id": lyrics_id,
        "offset": float(offset),
        "status": status,
        "created_at": now,
        "updated_at": now,
    }
    with _lock:
        conn = _connect()
        with conn:
            conn.execute(
                """
                INSERT INTO tracks (
                    id, title, artist, video_id, lyrics_id, offset, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    track["id"],
                    track["title"],
                    track["artist"],
                    track["video_id"],
                    track["lyrics_id"],
                    track["offset"],
                    track["status"],
                    track["created_at"],
                    track["updated_at"],
                ),
            )
    return track


def update_track(track_id: str, **fields: Any) -> dict | None:
    allowed = {"title", "artist", "video_id", "lyrics_id", "offset", "status"}
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        if not row:
            return None
        t = _track_row(row)
        assert t is not None
        for k, v in fields.items():
            if k not in allowed or v is None:
                continue
            if k == "offset":
                t[k] = float(v)
            elif k == "status":
                if v not in ("draft", "completed"):
                    raise ValueError("status must be draft or completed")
                if v == "completed":
                    if not t.get("video_id") or not t.get("lyrics_id"):
                        raise ValueError("completed requires video_id and lyrics_id")
                t[k] = v
            else:
                t[k] = v
        t["updated_at"] = time.time()
        with conn:
            conn.execute(
                """
                UPDATE tracks SET
                    title = ?, artist = ?, video_id = ?, lyrics_id = ?,
                    offset = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    t["title"],
                    t["artist"],
                    t["video_id"],
                    t["lyrics_id"],
                    t["offset"],
                    t["status"],
                    t["updated_at"],
                    track_id,
                ),
            )
        return t


def delete_track(track_id: str) -> bool:
    """Remove a track match (does not delete MV or lyrics)."""
    with _lock:
        conn = _connect()
        conn.execute("DELETE FROM align_jobs WHERE track_id = ?", (track_id,))
        cur = conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
        conn.commit()
        return cur.rowcount > 0


# --- Download jobs ---

def add_download_job(url_or_query: str) -> dict:
    now = time.time()
    job = {
        "id": new_id("dl_"),
        "url_or_query": url_or_query,
        "status": "queued",
        "progress": 0.0,
        "message": "Queued",
        "video_id": None,
        "created_at": now,
        "updated_at": now,
    }
    with _lock:
        conn = _connect()
        with conn:
            conn.execute(
                """
                INSERT INTO downloads (
                    id, url_or_query, status, progress, message, video_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job["id"],
                    job["url_or_query"],
                    job["status"],
                    job["progress"],
                    job["message"],
                    job["video_id"],
                    job["created_at"],
                    job["updated_at"],
                ),
            )
    return job


def update_download_job(job_id: str, **fields: Any) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM downloads WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        j = _download_row(row)
        assert j is not None
        for k, v in fields.items():
            if k in ("status", "progress", "message", "video_id") and v is not None:
                j[k] = v
        j["updated_at"] = time.time()
        with conn:
            conn.execute(
                """
                UPDATE downloads SET
                    status = ?, progress = ?, message = ?, video_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    j["status"],
                    float(j["progress"] or 0),
                    j["message"] or "",
                    j["video_id"],
                    j["updated_at"],
                    job_id,
                ),
            )
        return j


def get_download_job(job_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM downloads WHERE id = ?", (job_id,)).fetchone()
        return _download_row(row)


def list_download_jobs() -> list[dict]:
    with _lock:
        conn = _connect()
        rows = conn.execute("SELECT * FROM downloads ORDER BY created_at ASC").fetchall()
        return [_download_row(r) for r in rows]  # type: ignore[misc]


# --- Align jobs (remote Whisper) ---

def _align_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    proposed: list = []
    keys = row.keys()
    raw = row["proposed_json"] if "proposed_json" in keys else None
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                proposed = parsed
        except json.JSONDecodeError:
            proposed = []
    return {
        "id": row["id"],
        "track_id": row["track_id"],
        "status": row["status"],
        "progress": float(row["progress"] or 0),
        "message": row["message"] or "",
        "matched": row["matched"],
        "unmatched": row["unmatched"],
        "proposed": proposed,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


_ALIGN_ACTIVE = ("queued", "extracting", "aligning")


def add_align_job(track_id: str) -> dict:
    now = time.time()
    job = {
        "id": new_id("al_"),
        "track_id": track_id,
        "status": "queued",
        "progress": 0.0,
        "message": "Queued",
        "matched": None,
        "unmatched": None,
        "created_at": now,
        "updated_at": now,
    }
    with _lock:
        conn = _connect()
        with conn:
            conn.execute(
                """
                INSERT INTO align_jobs (
                    id, track_id, status, progress, message, matched, unmatched,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job["id"],
                    job["track_id"],
                    job["status"],
                    job["progress"],
                    job["message"],
                    job["matched"],
                    job["unmatched"],
                    job["created_at"],
                    job["updated_at"],
                ),
            )
    return job


def update_align_job(job_id: str, **fields: Any) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM align_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        j = _align_row(row)
        assert j is not None
        for k, v in fields.items():
            if k in ("status", "progress", "message", "matched", "unmatched") and v is not None:
                j[k] = v
            if k == "proposed":
                j["proposed"] = v if isinstance(v, list) else []
        j["updated_at"] = time.time()
        proposed_json = json.dumps(j.get("proposed") or [], ensure_ascii=False)
        with conn:
            conn.execute(
                """
                UPDATE align_jobs SET
                    status = ?, progress = ?, message = ?, matched = ?, unmatched = ?,
                    proposed_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    j["status"],
                    float(j["progress"] or 0),
                    j["message"] or "",
                    j["matched"],
                    j["unmatched"],
                    proposed_json,
                    j["updated_at"],
                    job_id,
                ),
            )
        return j


def get_align_job(job_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute("SELECT * FROM align_jobs WHERE id = ?", (job_id,)).fetchone()
        return _align_row(row)


def latest_align_job(track_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT * FROM align_jobs WHERE track_id = ? ORDER BY created_at DESC LIMIT 1",
            (track_id,),
        ).fetchone()
        return _align_row(row)


def active_align_job(track_id: str) -> dict | None:
    with _lock:
        conn = _connect()
        placeholders = ",".join("?" * len(_ALIGN_ACTIVE))
        row = conn.execute(
            f"""
            SELECT * FROM align_jobs
            WHERE track_id = ? AND status IN ({placeholders})
            ORDER BY created_at DESC LIMIT 1
            """,
            (track_id, *_ALIGN_ACTIVE),
        ).fetchone()
        return _align_row(row)
