#!/bin/sh
# Replace the database with a backup. Usage: sh scripts/restore.sh FILE --yes
set -eu
if [ "$#" -ne 2 ] || [ "$2" != "--yes" ] || [ ! -s "$1" ]; then
  echo "Usage: sh scripts/restore.sh backups/FILE.dump --yes (this REPLACES all data)" >&2
  exit 1
fi
# Restore into a spare database first, so a bad file cannot destroy the live one.
docker compose -f compose.selfhosted.yaml exec -T db dropdb -U ledger --if-exists ledger_restore
docker compose -f compose.selfhosted.yaml exec -T db createdb -U ledger ledger_restore
docker compose -f compose.selfhosted.yaml exec -T db pg_restore -U ledger -d ledger_restore --exit-on-error < "$1"
docker compose -f compose.selfhosted.yaml stop api
docker compose -f compose.selfhosted.yaml exec -T db dropdb -U ledger --force ledger
docker compose -f compose.selfhosted.yaml exec -T db psql -U ledger -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER DATABASE ledger_restore RENAME TO ledger"
docker compose -f compose.selfhosted.yaml up -d api
echo "Restored $1"
