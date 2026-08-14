#!/usr/bin/env bash
# Start the Whisper alignment worker (run on the Whisper PC).
cd "$(dirname "$0")"
export HOST="${HOST:-0.0.0.0}"
export PORT="${PORT:-8090}"
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python server.py
fi
exec python3 server.py
