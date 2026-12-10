#!/usr/bin/env bash
# Start Neo4j (the knowledge graph store) in Docker, bound to this machine only.
#
#   bash service/setup_neo4j.sh        make infra-up runs this
#   docker stop shelfguard-neo4j       stop it; the data stays in the volume shelfguard_neo4j
#
# The first time it gives Neo4j a random password and writes NEO4J_PASSWORD, NEO4J_URI and
# NEO4J_USER to .env (never to a file git tracks). It listens on 7688 (bolt) and 7475 (browser)
# so a Neo4j you already run on the usual 7687 and 7474 is left alone; set NEO4J_BOLT_PORT and
# NEO4J_HTTP_PORT in .env to change that. Nothing here is needed by make check, data, eval or demo.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
env_file="${ENV_FILE:-$root/.env}"
name=shelfguard-neo4j
touch "$env_file"
chmod 600 "$env_file"
set -a
. "$env_file"
set +a
bolt="${NEO4J_BOLT_PORT:-7688}"
http="${NEO4J_HTTP_PORT:-7475}"

if [ -z "${NEO4J_PASSWORD:-}" ]; then
    NEO4J_PASSWORD="$(od -An -N18 -tx1 /dev/urandom | tr -d ' \n')"
    [ -s "$env_file" ] && [ -n "$(tail -c1 "$env_file")" ] && echo >> "$env_file"
    {
        echo "NEO4J_PASSWORD=$NEO4J_PASSWORD"
        echo "NEO4J_URI=bolt://127.0.0.1:$bolt"
        echo "NEO4J_USER=neo4j"
    } >> "$env_file"
    echo "Wrote NEO4J_PASSWORD, NEO4J_URI and NEO4J_USER to $env_file."
fi

if docker ps -a --format '{{.Names}}' | grep -qx "$name"; then
    docker start "$name" >/dev/null
else
    docker run -d --name "$name" --restart unless-stopped \
        -p "127.0.0.1:$http:7474" -p "127.0.0.1:$bolt:7687" \
        -e "NEO4J_AUTH=neo4j/$NEO4J_PASSWORD" \
        -e NEO4J_server_memory_heap_initial__size=256m \
        -e NEO4J_server_memory_heap_max__size=512m \
        -e NEO4J_server_memory_pagecache_size=256m \
        -v shelfguard_neo4j:/data neo4j:5-community >/dev/null
fi

echo "Waiting for Neo4j..."
for _ in $(seq 1 60); do
    if docker exec "$name" cypher-shell -u neo4j -p "$NEO4J_PASSWORD" "RETURN 1" >/dev/null 2>&1; then
        echo "Neo4j is up: browser http://127.0.0.1:$http, bolt://127.0.0.1:$bolt"
        exit 0
    fi
    sleep 2
done
echo "Neo4j did not answer in two minutes: docker logs $name" >&2
exit 1
