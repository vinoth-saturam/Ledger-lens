#!/usr/bin/env bash
# Checks the deployed app. Reads the URL and admin sign-in from Terraform's outputs.
#   bash deploy/scripts/smoke_test.sh          health, front end, sign-in, warehouse, Neo4j
#   bash deploy/scripts/smoke_test.sh --run    also a dry-run test run on the active dataset:
#                                              minutes, and it uses the deployment's model
set -euo pipefail
tf="$(cd "$(dirname "$0")/../terraform" && pwd)"
here="$(cd "$(dirname "$0")" && pwd)"
url="$(terraform -chdir="$tf" output -raw app_url)"
email="$(terraform -chdir="$tf" output -raw admin_email)"
neo4j="$(terraform -chdir="$tf" output -raw neo4j_bolt_uri 2>/dev/null || true)"

rg="$(terraform -chdir="$tf" output -raw resource_group_name 2>/dev/null || echo rg-hack-ledger-lens)"
app="$(terraform -chdir="$tf" output -raw web_app_name 2>/dev/null || echo shelfguard-web)"

# After a deploy Azure keeps the old revision serving until the new one is healthy, then
# switches traffic and shuts the old one down. Checking (or starting a run) before that
# tests, or kills, the old revision. Wait until exactly one revision is active.
echo "Waiting for the new revision to take all traffic ..."
settled=false
for _ in $(seq 1 60); do
    latest="$(az containerapp show -g "$rg" -n "$app" --query properties.latestRevisionName -o tsv 2>/dev/null || true)"
    active="$(az containerapp revision list -g "$rg" -n "$app" --query "length([?properties.active])" -o tsv 2>/dev/null || echo 9)"
    state="$(az containerapp revision show -g "$rg" -n "$app" --revision "$latest" --query "[properties.runningState, properties.healthState, properties.trafficWeight]" -o tsv 2>/dev/null | tr '\n' ' ' || true)"
    if [ "$active" = "1" ] && [[ "$state" == RunningAtMaxScale\ Healthy\ 100* ]]; then settled=true; break; fi
    echo "  revision ${latest:-?}: active=$active state=${state:-?}"
    sleep 10
done
$settled || { echo "FAIL: the new revision did not take all traffic in 10 minutes"; exit 1; }
echo "OK   revision $latest is the only one active"

echo "App: $url"
echo "Commit: $(terraform -chdir="$tf" output -raw deployed_commit 2>/dev/null || echo unknown)"
code=000
for _ in $(seq 1 30); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$url/api/health" || true)"
    [ "$code" = "200" ] && break
    echo "  waiting for /api/health (got $code) ..."
    sleep 10
done
[ "$code" = "200" ] || { echo "FAIL: /api/health did not return 200"; exit 1; }

page="$(curl -fsS "$url/")"
if grep -qi '<div id="root"' <<<"$page"; then
    echo "OK   front end served"
else
    echo "FAIL: front end"
    exit 1
fi

args=(--email "$email")
[ -n "$neo4j" ] && [ "$neo4j" != "null" ] && args+=(--require-neo4j)
[ "${1:-}" = "--run" ] && args+=(--run)

SMOKE_PASSWORD="$(terraform -chdir="$tf" output -raw admin_password)" \
    python3 "$here/smoke_test.py" "$url" "${args[@]}"
