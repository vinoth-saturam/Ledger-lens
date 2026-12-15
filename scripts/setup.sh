#!/usr/bin/env bash
# One-time setup for ShelfGuard on Ubuntu / Debian / macOS / WSL.
#
#   bash scripts/setup.sh                 everything: Python env, data, database, web app, admin user
#   bash scripts/setup.sh --pipeline-only just Python env + data + .env (no Docker, no Node, no database)
#   bash scripts/setup.sh --with-neo4j    also start Neo4j (knowledge graph) in Docker
#   EMAIL=me@company.com bash scripts/setup.sh    admin email (default admin@shelfguard.local)
#
# Safe to run again: every step checks what is already done. Nothing leaves this machine.
# The database runs in Docker (container shelfguard-postgres, 127.0.0.1:5532); passwords are
# random and written only to .env (git ignores it).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
env_file="$root/.env"
pipeline_only=0
with_neo4j=0
for arg in "$@"; do
    case "$arg" in
        --pipeline-only) pipeline_only=1 ;;
        --with-neo4j) with_neo4j=1 ;;
        -h|--help) sed -n 2,11p "$0"; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

say() { printf '\n==> %s\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1; }
rand() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

# Put KEY=value in .env unless KEY already has a value.
set_env() {
    if grep -q "^$1=..*" "$env_file"; then return 0; fi
    sed -i.bak "/^$1=\$/d" "$env_file" && rm -f "$env_file.bak"
    [ -s "$env_file" ] && [ -n "$(tail -c1 "$env_file")" ] && echo >> "$env_file"
    echo "$1=$2" >> "$env_file"
}

say "1/6 Checking tools"
if ! need uv; then
    echo "uv not found; installing it (https://docs.astral.sh/uv/)."
    need curl || { echo "curl is needed to install uv: sudo apt install curl" >&2; exit 1; }
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
need make || { echo "make is missing: sudo apt install make" >&2; exit 1; }
echo "uv $(uv --version | cut -d' ' -f2) ok"

say "2/6 Settings file (.env)"
if [ ! -f "$env_file" ]; then
    cp .env.example "$env_file"
    echo "Created .env from .env.example (offline mode: MODEL_PROVIDER is empty)."
else
    echo ".env already exists; keeping it."
fi
chmod 600 "$env_file"

say "3/6 Python packages"
uv sync --all-extras

say "4/6 Made-up data (seed 42)"
if [ -f data/out/deductions.csv ]; then
    echo "data/out already exists; skipping."
else
    uv run python data/generate.py --seed 42 --out data/out
fi

if [ "$pipeline_only" = 1 ]; then
    say "Done (pipeline only)"
    echo "Run:  bash scripts/start.sh --pipeline     or    make eval && make demo"
    exit 0
fi

say "5/6 Database (PostgreSQL in Docker)"
need docker || { echo "Docker is needed for the web app: https://docs.docker.com/engine/install/ (or re-run with --pipeline-only)" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is installed but not running or not allowed for this user (try: sudo usermod -aG docker \$USER, then log in again)." >&2; exit 1; }
pg=shelfguard-postgres
port="${APP_DB_PORT:-5532}"
if ! grep -q '^APP_DATABASE_URL=..*' "$env_file"; then
    pw="$(rand)"
    if docker ps -a --format '{{.Names}}' | grep -qx "$pg"; then
        echo "Container $pg exists but .env has no password for it." >&2
        echo "Remove it (docker rm -f $pg; docker volume rm shelfguard_pg) or add APP_DATABASE_URL to .env, then re-run." >&2
        exit 1
    fi
    docker run -d --name "$pg" --restart unless-stopped \
        -p "127.0.0.1:$port:5432" \
        -e POSTGRES_USER=shelfguard -e "POSTGRES_PASSWORD=$pw" -e POSTGRES_DB=shelfguard_app \
        -v shelfguard_pg:/var/lib/postgresql/data postgres:16 >/dev/null
    echo "Waiting for PostgreSQL..."
    for _ in $(seq 1 60); do
        docker exec "$pg" pg_isready -U shelfguard -d shelfguard_app >/dev/null 2>&1 && break
        sleep 1
    done
    docker exec "$pg" psql -U shelfguard -d shelfguard_app -qc "CREATE DATABASE shelfguard_warehouse" >/dev/null
    set_env APP_DATABASE_URL "postgresql://shelfguard:$pw@127.0.0.1:$port/shelfguard_app"
    set_env WAREHOUSE_DATABASE_URL "postgresql://shelfguard:$pw@127.0.0.1:$port/shelfguard_warehouse"
else
    docker start "$pg" >/dev/null 2>&1 || true
    echo "APP_DATABASE_URL already set in .env; using it."
fi
make app-db
if grep -q '^WAREHOUSE_DATABASE_URL=..*' "$env_file"; then
    uv run --all-extras python -m service.manage warehouse-init || echo "Warehouse check failed; the app still runs without it."
fi
if [ "$with_neo4j" = 1 ]; then
    bash service/setup_neo4j.sh
fi

say "6/6 Web app and first user"
need node && need npm || { echo "Node.js 20.19+ (22 recommended) is needed for the web app: https://nodejs.org (or use nvm). Then re-run." >&2; exit 1; }
(cd frontend && npm ci --no-audit --no-fund && npm run build)
email="${EMAIL:-admin@shelfguard.local}"
uv run --all-extras python -m service.manage create-user --email "$email" --name "Admin" --role admin --generate

say "Setup complete"
echo "Start the app:   bash scripts/start.sh        (open http://127.0.0.1:8000)"
echo "Sign in with:    $email   (email only, unless APP_SIGN_IN=password in .env)"
