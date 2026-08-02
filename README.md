# Karaoke System (Karpathy Method)

Local karaoke system with Admin and User roles.

- **Admin**: Download MVs with `yt-dlp`, fetch lyrics from Genius.com, match MV + lyrics, overlay lyrics, mark tracks as Completed.
- **User**: See only Completed tracks and play them with lyric overlay on the MV.

## Quick start

```bash
# One-time setup (Python 3.12+)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Run server
./run.sh
# → http://127.0.0.1:8765
#   Admin: http://127.0.0.1:8765/admin.html
#   User:  http://127.0.0.1:8765/user.html
```

## Core Files

| File | Purpose |
|------|---------|
| `SPEC.md` | Full product specification (source of truth) |
| `AGENTS.md` | Persistent rules for the AI agent |
| `LOOP.md` | Prompt to start the autonomous improvement loop |
| `README.md` | This file |
| `backend/` | HTTP API: yt-dlp download, Genius lyrics, library |
| `public/` | Admin + User web UIs |
| `media/` | Local media + SQLite library |
| `tests/` | Checklist + smoke tests |

## Data storage
- **Catalog (source of truth):** `media/library.db` (SQLite) — videos metadata, lyrics (including line content), tracks, download jobs
- **Video files:** `media/videos/` (on disk; not stored inside SQLite)
- **Legacy:** if `media/library.json` exists and the DB is empty, it is imported on startup and renamed to `media/library.json.bak`


## Key Rules from Spec
- MVs are downloaded **only** via `yt-dlp`
- Lyrics are fetched from **Genius.com**
- Admin chooses which MV matches which lyrics
- Admin can overlay / sync lyrics on the MV
- **Only Completed tracks** are visible to users

## Admin flow
1. Paste a YouTube URL (or search term) → Download (yt-dlp)
2. Enter song title + artist (or Genius URL) → Fetch lyrics
3. Select MV + lyrics → Create draft match
4. Preview video, adjust lyric offset, Mark Completed

## User flow
1. Open User page → only Completed tracks listed
2. Select a track → MV plays with synchronized lyric overlay
3. Play / Pause / Seek / Volume controls

## Smoke test

```bash
./run.sh   # in one terminal
python3 tests/smoke_test.py
```
