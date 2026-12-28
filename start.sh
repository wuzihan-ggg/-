#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -f .venv/.installed ]; then
  python3.12 -m venv .venv
  .venv/bin/python -m pip install -r backend/requirements.txt
  touch .venv/.installed
fi
if [ ! -f frontend/dist/index.html ]; then
  (cd frontend && npm ci && npm run build)
fi
exec .venv/bin/python backend/launch.py
