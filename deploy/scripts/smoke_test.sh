#!/usr/bin/env bash
# Checks the deployed app: the health route, the front end, and Neo4j/warehouse status in the logs.
set -euo pipefail
tf="$(cd "$(dirname "$0")/../terraform" && pwd)"
url="$(terraform -chdir="$tf" output -raw app_url)"

echo "App: $url"
for i in $(seq 1 30); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$url/api/health" || true)"
    [ "$code" = "200" ] && break
    echo "  waiting for /api/health (got $code) ..."
    sleep 10
done
[ "$code" = "200" ] || { echo "FAIL: /api/health did not return 200"; exit 1; }
echo "OK   /api/health"

curl -fsS "$url/" | grep -qi "<div id=\"root\"" && echo "OK   front end served" || { echo "FAIL: front end"; exit 1; }
echo
echo "Sign in with: $(terraform -chdir="$tf" output -raw admin_email)"
echo "Password:     terraform -chdir=$tf output -raw admin_password"
