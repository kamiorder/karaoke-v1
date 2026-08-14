# Whisper alignment worker

Run this **on the machine that has the GPU (or spare CPU)**, not on the karaoke PC.

The karaoke app extracts a small mono MP3 from the MV and POSTs it here with the official Genius lines. This worker timestamps those lines and returns them. It never replaces the lyric text.

## Setup (Whisper PC)

Copy this folder onto the other machine. Commands below are **PowerShell** (Windows).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# CUDA 12 libs (required on Windows — a GeForce driver is not enough)
.\.venv\Scripts\python.exe -m pip install "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*"

# first request downloads the model weights
$env:HOST = "0.0.0.0"
$env:PORT = "8090"
# optional: shared secret so other LAN devices cannot burn the GPU
$env:WHISPER_TOKEN = "pick-a-secret"

# recommended on an NVIDIA GPU (e.g. 4060 Ti 16GB)
$env:WHISPER_DEVICE = "cuda"
$env:WHISPER_MODEL = "large-v3"
$env:WHISPER_COMPUTE_TYPE = "float16"

.\.venv\Scripts\python.exe server.py
```

If you already created the venv, only the extra pip line + a worker restart is needed.

`cublas64_12.dll is not found` means CTranslate2 cannot see CUDA 12. Install the two `nvidia-*` packages above (preferred) or install [CUDA Toolkit 12.x](https://developer.nvidia.com/cuda-downloads) and make sure its `bin` folder is on `PATH`. CUDA 13-only installs do not provide `cublas64_12.dll`.

Env vars set this way last for the current PowerShell window only. Check locally:

```powershell
Invoke-RestMethod http://127.0.0.1:8090/v1/health
# or with a token:
Invoke-RestMethod http://127.0.0.1:8090/v1/health -Headers @{ Authorization = "Bearer pick-a-secret" }
```

From the karaoke PC (Linux):

```bash
curl http://192.168.x.x:8090/v1/health
# or with a token:
curl -H "Authorization: Bearer pick-a-secret" http://192.168.x.x:8090/v1/health
```

If you run the worker on Linux instead of Windows:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export HOST=0.0.0.0 PORT=8090
export WHISPER_TOKEN=pick-a-secret
export WHISPER_DEVICE=cuda WHISPER_MODEL=large-v3 WHISPER_COMPUTE_TYPE=float16
.venv/bin/python server.py
```

## Karaoke PC

```bash
export WHISPER_URL=http://192.168.x.x:8090
export WHISPER_TOKEN=pick-a-secret   # if the worker has one
./run.sh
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
