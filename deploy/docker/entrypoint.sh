#!/usr/bin/env bash
# Container start: wait for Neo4j (if configured), migrate the database, create the first
# admin once, then serve. Migrations are idempotent, so any number of restarts is safe.
set -euo pipefail

if [ -n "${NEO4J_URI:-}" ]; then
    hostport="${NEO4J_URI#*://}"
    host="${hostport%%:*}"
    port="${hostport##*:}"
    echo "Waiting for Neo4j at ${host}:${port} ..."
    for _ in $(seq 1 60); do
        if (exec 3<>"/dev/tcp/${host}/${port}") 2>/dev/null; then
            sleep 5 # the port opens a little before Neo4j accepts logins
            break
        fi
        sleep 3
    done
fi

echo "Migrating the app database ..."
python -m service.manage migrate

python /app/deploy/docker/bootstrap_admin.py

exec uvicorn service.main:create_app --factory \
    --host 0.0.0.0 --port 8000 \
    --proxy-headers --forwarded-allow-ips='*'
