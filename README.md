# Karaoke System (Karpathy Method)

Local karaoke system with Admin and User roles.

- **Admin**: Download MVs with `yt-dlp`, fetch lyrics from Genius.com, match MV + lyrics, overlay lyrics, mark tracks as Completed.
- **User**: See only Completed tracks and play them with lyric overlay on the MV.

## Quick start

```bash
./run.sh
# → http://127.0.0.1:8765
#   Admin: http://127.0.0.1:8765/admin.html
#   User:  http://127.0.0.1:8765/user.html
```

`./run.sh` creates `.venv` and installs deps the first time.

Optional Whisper auto-timing: on the karaoke PC put this in `.env` (see `env.example`), then `./run.sh` again:

```
WHISPER_URL=http://192.168.x.x:8090
WHISPER_TOKEN=pick-a-secret
```

On the GPU PC: `whisper-worker/run.sh` (or `.\run.ps1` in PowerShell). See `whisper-worker/README.md`.

If YouTube returns HTTP 429 / “not a bot”, add to `.env`:

```
YTDLP_COOKIES_FROM_BROWSER=chromium
```

or put a Netscape cookies export at `media/youtube.cookies.txt`.

## Core Files

| File | Purpose |
|------|---------|
| `SPEC.md` | Full product specification (source of truth) |
| `AGENTS.md` | Persistent rules for the AI agent |
| `LOOP.md` | Prompt to start the autonomous improvement loop |
| `README.md` | This file |
| `backend/` | HTTP API: yt-dlp download, Genius lyrics, library, remote Whisper client |
| `public/` | Admin + User web UIs |
| `media/` | Local media + SQLite library |
| `whisper-worker/` | Optional LAN worker (run on the other PC, not here) |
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
4. Optional: **Auto-time with Whisper** (LAN worker timestamps the Genius lines)
5. Preview video, adjust leftover lines / offset, Mark Completed

## User flow
1. Open User page → only Completed tracks listed
2. Select a track → MV plays with synchronized lyric overlay
3. Play / Pause / Seek / Volume controls

## Smoke test

```bash
./run.sh   # in one terminal
python3 tests/smoke_test.py
python3 tests/test_align.py   # Whisper line-matching (no GPU)
```

`ffmpeg` is required on this PC if you use Auto-time (audio extract only; the full MV is not uploaded).
