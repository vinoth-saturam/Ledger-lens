#!/usr/bin/env bash
# Start ShelfGuard after scripts/setup.sh.
#
#   bash scripts/start.sh               web app on http://127.0.0.1:8000 (built front end)
#   bash scripts/start.sh --dev         API on :8000 and the Vite dev server on :5173 (hot reload)
#   bash scripts/start.sh --pipeline    no web app: make eval, then make demo
#
# Ctrl+C stops what this script started. The database container keeps running.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
mode=app
case "${1:-}" in
    --dev) mode=dev ;;
    --pipeline) mode=pipeline ;;
    "") ;;
    -h|--help) sed -n 2,8p "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

[ -f .env ] || { echo "No .env yet: run  bash scripts/setup.sh  first." >&2; exit 1; }
[ -f data/out/deductions.csv ] || { echo "No data yet: run  bash scripts/setup.sh  first." >&2; exit 1; }

if [ "$mode" = pipeline ]; then
    make eval DATA_DIR=data/out
    make demo DATA_DIR=data/out
    exit 0
fi

# Bring the containers back if Docker has them stopped.
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    for c in shelfguard-postgres shelfguard-neo4j; do
        docker ps -a --format '{{.Names}}' | grep -qx "$c" && docker start "$c" >/dev/null || true
    done
fi
make app-db

if [ "$mode" = dev ]; then
    uv run --all-extras uvicorn service.main:create_app --factory --host 127.0.0.1 --port 8000 &
    api=$!
    trap 'kill $api 2>/dev/null || true' EXIT INT TERM
    cd frontend
    [ -d node_modules ] || npm ci --no-audit --no-fund
    echo "Open http://localhost:5173"
    npm run dev
else
    [ -f frontend/dist/index.html ] || (cd frontend && npm ci --no-audit --no-fund && npm run build)
    echo "Open http://127.0.0.1:8000"
    uv run --all-extras uvicorn service.main:create_app --factory --host 127.0.0.1 --port 8000
fi
