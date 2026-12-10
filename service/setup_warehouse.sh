#!/usr/bin/env bash
# Create the warehouse's own role and database on the SAME local PostgreSQL as the app, once.
#
#   bash service/setup_warehouse.sh       asks for your sudo password
#
# It creates (only if missing) the role and database "shelfguard_warehouse", gives the role a
# new random password and writes WAREHOUSE_DATABASE_URL to .env. The app's database and role
# are not touched, and the warehouse role cannot connect to the app database.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
env_file="${ENV_FILE:-$root/.env}"
host="${APP_DB_HOST:-127.0.0.1}"
port="${APP_DB_PORT:-5532}"
admin="${ADMIN_PSQL:-sudo -u postgres psql}"

if [ -f "$env_file" ] && grep -q '^WAREHOUSE_DATABASE_URL=..*' "$env_file"; then
    echo "WAREHOUSE_DATABASE_URL is already set in $env_file; nothing to do."
    exit 0
fi

password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"

{
    printf "\\\\set pw '%s'\n" "$password"
    cat <<'SQL'
SELECT 'CREATE ROLE shelfguard_warehouse LOGIN'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'shelfguard_warehouse') \gexec
SELECT format('ALTER ROLE shelfguard_warehouse LOGIN PASSWORD %L', :'pw') \gexec
SELECT 'CREATE DATABASE shelfguard_warehouse OWNER shelfguard_warehouse'
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'shelfguard_warehouse') \gexec
REVOKE CONNECT ON DATABASE shelfguard_warehouse FROM PUBLIC;
GRANT CONNECT ON DATABASE shelfguard_warehouse TO shelfguard_warehouse;
SQL
} | (cd /tmp && $admin -p "$port" -v ON_ERROR_STOP=1 -q -o /dev/null)

touch "$env_file"
chmod 600 "$env_file"
[ -s "$env_file" ] && [ -n "$(tail -c1 "$env_file")" ] && echo >> "$env_file"
echo "WAREHOUSE_DATABASE_URL=postgresql://shelfguard_warehouse:$password@$host:$port/shelfguard_warehouse" >> "$env_file"
echo "Database shelfguard_warehouse is ready. The connection string is in $env_file."
