#!/usr/bin/env bash
# Create the application's own role and database on the local PostgreSQL, once.
#
#   bash service/setup_db.sh              asks for your sudo password
#
# It creates (only if missing) the role and database "shelfguard_app", gives the role a
# new random password and writes APP_DATABASE_URL to .env. No other database is touched.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
env_file="${ENV_FILE:-$root/.env}"
host="${APP_DB_HOST:-127.0.0.1}"
port="${APP_DB_PORT:-5532}"
admin="${ADMIN_PSQL:-sudo -u postgres psql}"

if [ -f "$env_file" ] && grep -q '^APP_DATABASE_URL=..*' "$env_file"; then
    echo "APP_DATABASE_URL is already set in $env_file; nothing to do."
    exit 0
fi

password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"

# The password goes in on standard input, so it never shows in the process list.
{
    printf "\\\\set pw '%s'\n" "$password"
    cat <<'SQL'
SELECT 'CREATE ROLE shelfguard_app LOGIN'
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'shelfguard_app') \gexec
SELECT format('ALTER ROLE shelfguard_app LOGIN PASSWORD %L', :'pw') \gexec
SELECT 'CREATE DATABASE shelfguard_app OWNER shelfguard_app'
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'shelfguard_app') \gexec
REVOKE CONNECT ON DATABASE shelfguard_app FROM PUBLIC;
GRANT CONNECT ON DATABASE shelfguard_app TO shelfguard_app;
SQL
} | (cd /tmp && $admin -p "$port" -v ON_ERROR_STOP=1 -q -o /dev/null)

touch "$env_file"
chmod 600 "$env_file"
# Make sure the new line does not join the last one.
[ -s "$env_file" ] && [ -n "$(tail -c1 "$env_file")" ] && echo >> "$env_file"
echo "APP_DATABASE_URL=postgresql://shelfguard_app:$password@$host:$port/shelfguard_app" >> "$env_file"
echo "Database shelfguard_app is ready. The connection string is in $env_file."
