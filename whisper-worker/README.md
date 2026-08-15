# Whisper alignment worker

Run this **on the machine that has the GPU (or spare CPU)**, not on the karaoke PC.

The karaoke app extracts a small mono MP3 from the MV and POSTs it here with the official Genius lines. This worker timestamps those lines and returns them. It never replaces the lyric text.

## Setup (Whisper PC)

Copy this folder onto the GPU machine.

**Linux / Git Bash:** `./run.sh`  
**PowerShell:** `.\run.ps1`

That creates `.venv`, installs `faster-whisper` (and CUDA 12 DLLs on Windows), then listens on `0.0.0.0:8090` with `large-v3` on CUDA.

Optional: copy `env.example` to `.env` in this folder to set `WHISPER_TOKEN` or override model/device.

`cublas64_12.dll is not found` means CUDA 12 runtime DLLs are missing. `run.ps1` / `run.sh` already try to `pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*`. If that failed, run it once by hand or install [CUDA Toolkit 12.x](https://developer.nvidia.com/cuda-downloads). A game driver is not enough. CUDA 13-only installs do not provide `cublas64_12.dll`.

Check locally:

```powershell
Invoke-RestMethod http://127.0.0.1:8090/v1/health
```

```bash
curl http://127.0.0.1:8090/v1/health
```

## Karaoke PC

Put the worker URL in the karaoke `.env`, then `./run.sh`:

```
WHISPER_URL=http://192.168.x.x:8090
WHISPER_TOKEN=pick-a-secret
```

`ffmpeg` must be installed on the karaoke PC (used to extract audio). The full MV is never uploaded.

## API

`GET /v1/health` → `{ ok, status, model, device }`

`POST /v1/align` `multipart/form-data`

| field | meaning |
|---|---|
| `audio` | extracted track (mp3/wav/…) |
| `lyrics` | JSON `[{ "text": "…", "time": null }, …]` |
| `language` | optional hint (`en`, …) |

One job at a time. A second request gets `429` until the first finishes.

## Notes

- CPU works but a 3–5 minute song can take several minutes. GPU is much faster.
- Random `GET /` or `/cgi/…` 404s in the log are other LAN devices probing the port. Harmless if `WHISPER_TOKEN` is set.
- Alignment is a first pass. Review in Admin preview before marking Completed.
- To upgrade later (e.g. WhisperX), keep this `/v1/align` contract so the karaoke app does not change.
