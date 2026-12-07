#!/usr/bin/env bash
# serve.sh PORT [FAULT] — start the reference stub
cd "$(dirname "$0")/reference_server"
FAULT="${2:-}" SIMULATION_SECRET=demo-only-not-a-secret exec ../.venv-suite/bin/uvicorn server:app --port "$1" --log-level warning
