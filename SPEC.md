# Karaoke System – Specification (Updated)

## Goal
Build a karaoke system where:
- An **admin** can download Music Videos (MVs) using `yt-dlp`, fetch lyrics from Genius.com, match an MV with lyrics, and create a completed karaoke track with lyrics overlaid on the video.
- **Users** only see completed tracks (MV + lyrics ready) and can select + play them with synchronized lyric overlay.

## Roles

### Admin
- Search / paste a YouTube URL (or search query) and download the MV using `yt-dlp`
- Fetch lyrics for a song from Genius.com
- Choose which downloaded MV matches which lyrics
- Overlay / synchronize lyrics onto the MV
- Optionally request **assistive** line timing from a remote Whisper worker (LAN); admin must still review and can edit
- Mark a track as “completed” only when both MV and lyrics are ready and matched
- Manage the library of completed tracks

### User
- Browse only **completed** karaoke tracks
- Select a track and play it
- See the MV with lyrics overlaid / synchronized
- Basic playback controls (play, pause, seek, volume)

## Core Requirements (v1)

### 1. Admin – Download MV
- Accept a YouTube URL (or search term)
- Use `yt-dlp` to download the video (prefer best quality reasonable for local use)
- Store the downloaded MV in a local media library
- Show download progress / status
- List previously downloaded MVs

### 2. Admin – Fetch Lyrics
- Accept song title + artist (or Genius URL / search)
- Fetch lyrics from Genius.com
- Prefer timed lyrics if available; otherwise plain lyrics that can later be timed
- Store lyrics linked to a song identity
- Allow manual correction / editing of fetched lyrics
- Treat full-line square brackets as **cues**, not sung text: `[Verse 1: Ruka, Asa]`, `[All]`, `[Crowd]`. They say **who** sings the lines that follow (duet parts, crowd, etc.). Overlay skips cue lines and can show the current voice. A later karaoke-style display will restyle these parts.

### 3. Admin – Match & Complete
- UI to pair a downloaded MV with a lyrics set
- Ability to adjust timing / sync of lyrics against the video (basic offset or simple line timing)
- Optional: send extracted audio + official Genius lines to a **remote** Whisper worker, which returns timestamps on those same lines (text is never replaced). Admin chooses the worker path from the UI (WhisperX vs a Whisper model size) per Auto-time click. The worker result is a **proposed** lyric set; existing lyrics stay until the admin clicks Apply.
- Preview the MV with lyrics overlay
- Mark a track as **Completed** only when:
  - An MV is selected
  - Lyrics are selected / attached
  - Basic sync has been set (or accepted)
- Only Completed tracks appear in the User library

### 4. Lyrics Overlay on MV
- During playback, display lyrics synchronized with the video
- Highlight the current line
- Support simple timed format (LRC or equivalent internal timing)
- Overlay should be readable over the video (semi-transparent background or strong contrast)

### 5. User Experience
- List of Completed tracks only
- Select a track → play the MV with lyrics overlay
- Standard controls: Play / Pause / Seek / Volume
- Clean, full-screen friendly playback view

### 6. Data & Storage
- Local storage of:
  - Downloaded MVs
  - Lyrics files / data
  - Track metadata (title, artist, status: draft / completed, matched files, timing offset)
- Clear separation between draft (admin only) and completed (visible to users)

## Non-Goals (Do Not Build in v1)
- Real-time vocal pitch scoring / singer scoring
- Microphone input or vocal effects
- Multi-user simultaneous rooms / party mode
- Cloud sync or multi-device accounts (a LAN Whisper worker is not an account system)
- Automatic **perfect** lyric timing — remote Whisper may propose line times, but the admin must still be able to adjust and must review before Completed
- Mobile-native apps (responsive web is enough)
- Advanced video editing features
- Paid song licensing systems

## Technical Constraints & Preferences
- Use `yt-dlp` for all YouTube / MV downloads (do not use other downloaders)
- Lyrics primarily sourced from Genius.com
- Prefer a local-first architecture (can be a local web app + backend scripts/services)
- Keep the stack as simple as practical (e.g. Node/Python backend + simple frontend)
- MVs and lyrics must live on local disk after download
- Only Completed tracks are exposed to the user-facing app
- If Whisper alignment is used, the model is **not** hosted on the karaoke PC; it is called via a configured LAN URL (`WHISPER_URL`). Karaoke sends extracted audio, never the full MV.
- The LAN worker may force-align official Genius lines with WhisperX for tighter times. faster-whisper remains the fallback. Lyric text is never replaced.

## Success Criteria
- Admin can download an MV via `yt-dlp` from a YouTube URL
- Admin can fetch lyrics from Genius for a song
- Admin can match an MV with lyrics and mark the track as Completed
- Admin can request remote Whisper line timing, then preview and edit before Completed
- Admin can preview lyrics overlaid on the MV
- User app shows only Completed tracks
- User can select a completed track and play the MV with synchronized lyric overlay
- Playback controls work (play/pause/seek/volume)

## Definition of Done
- All Core Requirements above are implemented and working end-to-end
- A full flow is possible: Download MV → Fetch lyrics → Match → (optional Whisper auto-time) → review/adjust → Complete → User plays with overlay
- No Non-Goals features have been added
- Code remains reasonably simple and documented enough for future changes

## Allowed Changes
Agent may create and modify:
- Backend code (download, lyrics fetch, library management)
- Frontend (Admin UI + User UI)
- Storage structure and metadata
- Tests / verification scripts

Agent must not:
- Replace `yt-dlp` with another downloader
- Skip the “Completed only” rule for users
- Implement Non-Goals
- Over-complicate with unnecessary frameworks
