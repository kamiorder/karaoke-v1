# Verifier Checklist (Updated)

## Admin Flows
- [x] Can submit a YouTube URL and download the MV using yt-dlp
- [x] Downloaded MV appears in the media library
- [x] Can search / request lyrics from Genius.com for a song
- [x] Fetched lyrics can be viewed and edited
- [x] Can select one MV and one lyrics set and match them
- [x] Can adjust basic lyric timing / offset against the video
- [x] Can request remote Whisper auto-timing (or get a clear error if `WHISPER_URL` is unset / worker down)
- [x] After Whisper, can still edit line times and offset; track is not auto-completed
- [x] Can preview the MV with lyrics overlay
- [x] Can mark a matched track as **Completed**
- [x] Incomplete / draft tracks are not visible to the user app

## User Flows
- [x] User library shows only Completed tracks
- [x] User can select a Completed track
- [x] MV plays with lyrics overlaid / synchronized
- [x] Current lyric line is highlighted
- [x] Play / Pause / Seek / Volume work

## Constraints
- [x] yt-dlp is used for downloads (no alternative downloader)
- [x] Lyrics source is Genius.com (primary)
- [x] Whisper, if used, is a remote worker (`WHISPER_URL`) — model is not loaded on the karaoke PC
- [x] No Non-Goals features were added
- [x] Local storage is used for MVs and lyrics after download

## Definition of Done
When all Admin and User flows above work end-to-end and Constraints are respected, v1 is considered done.

## Automated verification
Run the server (`./run.sh`), then:

```bash
python3 tests/smoke_test.py
python3 tests/test_align.py
```
