#!/bin/bash
set -euo pipefail
umask 077
trap '/usr/local/sbin/a2a-alert backup' ERR
cd /home/ubuntu/exchange
install -d -m 700 /var/backups/a2a
target=/var/backups/a2a/exchange-$(date -u +%F).dump
temporary=$(mktemp "$target.tmp.XXXXXXXX")
trap 'rm -f -- "$temporary"' EXIT
docker compose exec -T db pg_dump -U postgres -Fc --exclude-table-data=public.browser_sessions exchange > "$temporary"
/usr/local/sbin/a2a-verify-restore < "$temporary"
mv "$temporary" "$target"
find /var/backups/a2a -type f -name 'exchange-????-??-??.dump' -mtime +6 -delete
