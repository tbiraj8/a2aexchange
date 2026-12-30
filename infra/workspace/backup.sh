#!/bin/bash
set -euo pipefail
umask 077
trap '/usr/local/sbin/a2a-alert backup' ERR
cd /home/ubuntu/exchange
install -d -m 700 /var/backups/a2a
target=/var/backups/a2a/exchange-$(date -u +%F).dump
docker compose exec -T db pg_dump -U postgres -Fc exchange > "$target.tmp"
/usr/local/sbin/a2a-verify-restore < "$target.tmp"
mv "$target.tmp" "$target"
find /var/backups/a2a -type f -name 'exchange-????-??-??.dump' -mtime +6 -delete
