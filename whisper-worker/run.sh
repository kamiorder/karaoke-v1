#!/usr/bin/env bash
# One command on the GPU / Whisper PC: venv, deps, then listen.
set -euo pipefail
cd "$(dirname "$0")"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

py=""
if [[ -x .venv/bin/python ]]; then
  py=.venv/bin/python
elif [[ -x .venv/Scripts/python.exe ]]; then
  py=.venv/Scripts/python.exe
fi
if [[ -z "$py" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    python3 -m venv .venv
  else
    python -m venv .venv
  fi
  if [[ -x .venv/bin/python ]]; then
    py=.venv/bin/python
  else
    py=.venv/Scripts/python.exe
  fi
fi

if [[ ! -f .venv/.deps-ok || requirements.txt -nt .venv/.deps-ok ]]; then
  "$py" -m pip install -r requirements.txt
  # Windows needs CUDA 12 DLLs next to the venv (a GeForce driver is not enough)
  case "$(uname -s 2>/dev/null || echo unknown)" in
    MINGW*|MSYS*|CYGWIN*)
      "$py" -m pip install "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*" || true
      ;;
  esac
  touch .venv/.deps-ok
fi

export HOST="${HOST:-0.0.0.0}"
export PORT="${PORT:-8090}"
export WHISPER_DEVICE="${WHISPER_DEVICE:-cuda}"
export WHISPER_MODEL="${WHISPER_MODEL:-large-v3}"
export WHISPER_COMPUTE_TYPE="${WHISPER_COMPUTE_TYPE:-float16}"
export WHISPER_ALIGNER="${WHISPER_ALIGNER:-auto}"

if [[ "${WHISPER_ALIGNER}" == "whisperx" || "${WHISPER_ALIGNER}" == "auto" ]]; then
  if ! "$py" -c "import whisperx" >/dev/null 2>&1; then
    echo "Installing whisperx into .venv (this can take several minutes)…"
    "$py" -m pip install -U pip || true
    if ! "$py" -m pip install -r requirements-whisperx.txt || ! "$py" -c "import whisperx" >/dev/null 2>&1; then
      echo "WARN: still no module whisperx. Worker will start with faster-whisper."
      echo "  Fix: $py -m pip install whisperx"
    else
      echo "whisperx import OK"
    fi
  fi
  # whisperx's pip package installs CPU torch. A plain pip install will not
  # replace a newer CPU wheel (e.g. 2.8.0). Uninstall, then install CUDA torch
  # into THIS .venv (system python having CUDA does not help the worker).
  if [[ "${WHISPER_DEVICE}" == "cuda" ]] && "$py" -c "import whisperx" >/dev/null 2>&1; then
    if ! "$py" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >/dev/null 2>&1; then
      echo "whisperx is present, but $py has CPU-only torch. Installing CUDA torch into .venv…"
      install_cuda_torch() {
        echo "Replacing venv CPU torch with CUDA torch from $1 …"
        "$py" -m pip uninstall -y torch torchaudio torchvision || true
        "$py" -m pip install torch torchaudio --index-url "$1" || true
      }
      install_cuda_torch "https://download.pytorch.org/whl/cu126"
      if ! "$py" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >/dev/null 2>&1; then
        install_cuda_torch "https://download.pytorch.org/whl/cu124"
      fi
      if "$py" -c "import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)" >/dev/null 2>&1; then
        echo "torch CUDA OK ($py)"
      else
        echo "WARN: $py still has no CUDA. WhisperX stays off; faster-whisper still uses the GPU."
        echo "  System python may already have CUDA — that is a different install."
        echo "  Fix on this GPU PC, using the venv python:"
        echo "  $py -m pip uninstall -y torch torchaudio torchvision"
        echo "  $py -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu126"
      fi
    fi
  fi
fi

echo "Whisper worker → http://${HOST}:${PORT}"
echo "  device=${WHISPER_DEVICE} model=${WHISPER_MODEL} aligner=${WHISPER_ALIGNER}"

exec "$py" server.py
