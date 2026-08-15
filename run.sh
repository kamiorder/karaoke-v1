#!/usr/bin/env bash
# One command: create venv if needed, install deps, start karaoke.
set -euo pipefail
cd "$(dirname "$0")"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
if [[ ! -f .venv/.deps-ok || requirements.txt -nt .venv/.deps-ok ]]; then
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/.deps-ok
fi

echo "Karaoke → http://127.0.0.1:8765"
echo "  Admin  http://127.0.0.1:8765/admin.html"
echo "  User   http://127.0.0.1:8765/user.html"
if [[ -n "${WHISPER_URL:-}" ]]; then
  echo "  Whisper ${WHISPER_URL}"
else
  echo "  Whisper unset (optional: put WHISPER_URL=http://… in .env)"
fi

exec .venv/bin/python backend/server.py
