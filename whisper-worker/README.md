# Whisper alignment worker

Run this **on the machine that has the GPU (or spare CPU)**, not on the karaoke PC.

The karaoke app extracts a small mono MP3 from the MV and POSTs it here with the official Genius lines. This worker timestamps those lines and returns them. It never replaces the lyric text.

## Setup (Whisper PC)

Copy this folder onto the GPU machine.

**Linux / Git Bash:** `./run.sh`  
**PowerShell:** `.\run.ps1`

That creates `.venv`, installs `faster-whisper` (and CUDA 12 DLLs on Windows), then listens on `0.0.0.0:8090` with `large-v3` on CUDA.

If WhisperX can be imported **and** its PyTorch build has CUDA, official Genius lines are **force-aligned** to the audio for tighter times. `.\run.ps1` / `./run.sh` try to `pip install whisperx` into `.venv`, then replace the CPU torch wheel that package pulls.

If you still see `No module named 'whisperx'`, on the **GPU PC** (not the karaoke PC):

```powershell
.\.venv\Scripts\python.exe -m pip install -U pip whisperx
.\run.ps1
```

`Torch not compiled with CUDA enabled` means the **venv** has CPU-only PyTorch. System `python` can still print `CUDA Available: True` — that is a different install. On the **GPU PC**, force the CUDA wheel into `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pip uninstall -y torch torchaudio torchvision
.\.venv\Scripts\python.exe -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu126
.\.venv\Scripts\python.exe -c "import torch; print(torch.__file__, torch.cuda.is_available(), torch.version.cuda)"
.\run.ps1
```

faster-whisper stays installed and still uses the GPU via CTranslate2. Pick a Whisper size in Admin if WhisperX is not available. Set `WHISPER_ALIGNER=whisper` in `.env` to skip WhisperX entirely.

Optional: copy `env.example` to `.env` in this folder to set `WHISPER_TOKEN` or override model/device/aligner.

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

`GET /v1/health` → `{ ok, status, model, device, aligner, whisperx }`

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
- Alignment is assistive. Review in Admin preview before marking Completed.
- `WHISPER_ALIGNER=auto` (default): WhisperX force-align of official lyrics when installed, else faster-whisper. Karaoke `/v1/align` contract does not change.
