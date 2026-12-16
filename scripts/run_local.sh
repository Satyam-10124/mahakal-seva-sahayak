#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ -f ".venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
fi

export PYTHONPATH="$ROOT_DIR"
TRANSPORT="${1:-webrtc}"

echo "Starting Mahakal Seva Sahayak FastAPI backend on :8000 ..."
uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}" &
API_PID=$!

trap 'kill "$API_PID" 2>/dev/null || true' EXIT

sleep 2
echo "Starting Voice Agent (transport=${TRANSPORT}) on :8001 ..."
python -m agent.bot --transport "$TRANSPORT" --host 0.0.0.0 --port "${AGENT_PORT:-8001}"
