#!/bin/sh
# Write a compressed database backup to backups/. Run from the project folder.
set -eu
umask 077  # backups contain personal and financial data
mkdir -p backups
file="backups/ledger-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose -f compose.selfhosted.yaml exec -T db pg_dump -U ledger -Fc ledger > "$file.part"
mv "$file.part" "$file"  # a failed dump never looks like a backup
echo "$file"
