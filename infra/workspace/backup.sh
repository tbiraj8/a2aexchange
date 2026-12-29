#!/bin/bash
set -euo pipefail
umask 077
cd /home/ubuntu/exchange
trap 'logger -p daemon.err -t a2a-workspace "Database export failed"' ERR
install -d -m 700 /var/backups/a2a
target=/var/backups/a2a/exchange-$(date -u +%F).dump
docker compose exec -T db pg_dump -U postgres -Fc exchange > "$target.tmp"
docker compose exec -T db pg_restore -l < "$target.tmp" >/dev/null
mv "$target.tmp" "$target"
find /var/backups/a2a -type f -name 'exchange-????-??-??.dump' -mtime +6 -delete
