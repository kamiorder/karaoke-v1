#!/usr/bin/env bash
# Start the local karaoke server
cd "$(dirname "$0")"
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python backend/server.py
fi
exec python3 backend/server.py
