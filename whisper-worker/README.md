# Whisper alignment worker

Run this **on the machine that has the GPU (or spare CPU)**, not on the karaoke PC.

The karaoke app extracts a small mono MP3 from the MV and POSTs it here with the official Genius lines. This worker timestamps those lines and returns them. It never replaces the lyric text.

## Setup (Whisper PC)

```bash
# copy this folder onto the other machine, then:
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# first request downloads the model weights
export HOST=0.0.0.0
export PORT=8090
# optional: shared secret so other LAN devices cannot burn the GPU
export WHISPER_TOKEN=pick-a-secret

# optional overrides
# export WHISPER_MODEL=large-v3    # default: large-v3 on CUDA, small on CPU
# export WHISPER_DEVICE=cuda       # default: cuda if available, else cpu
# export WHISPER_COMPUTE_TYPE=float16

.venv/bin/python server.py
```

Check from the karaoke PC:

```bash
curl http://192.168.x.x:8090/v1/health
# or with a token:
curl -H "Authorization: Bearer pick-a-secret" http://192.168.x.x:8090/v1/health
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
- Alignment is a first pass. Review in Admin preview before marking Completed.
- To upgrade later (e.g. WhisperX), keep this `/v1/align` contract so the karaoke app does not change.
