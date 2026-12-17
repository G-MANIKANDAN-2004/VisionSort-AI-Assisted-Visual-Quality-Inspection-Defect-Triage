#!/usr/bin/env bash
# Run the API + website locally (SQLite). Usage: ./run.sh
set -e
cd "$(dirname "$0")"
[ -f .env ] && set -a && . ./.env && set +a
export PYTHONPATH=backend
uvicorn app.main:app --reload --port 8000
