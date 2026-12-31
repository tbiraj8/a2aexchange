#!/bin/bash
# Run as root on the dedicated host. Emit no credentials or job data.
set -euo pipefail
trap '/usr/local/sbin/a2a-alert health' ERR
cd /home/ubuntu/exchange
# Check both storage locations. Reserve at least 2 GiB on each filesystem.
for directory in /var/backups /var/lib/docker; do
    free_kib=$(df -Pk "$directory" | awk 'NR==2 {print $4}')
    test "$free_kib" -ge 2097152
done
curl -fsS --max-time 8 --resolve app.a2aexchange.net:443:127.0.0.1 https://app.a2aexchange.net/api/ready >/dev/null
running=$(docker compose ps --status running --services)
active=$(docker compose exec -T gateway python - active buyer < preview/workspace.py)
docker compose exec -T gateway python - "$active" <<'PY'
import sys
from backend.controls import reconcile_workspace
from backend.main import connect
from backend.registry import seller_health
with connect() as db:
    report = reconcile_workspace(db, "preview")
    if not report["ok"] or report["accounts_checked"] < 3:
        raise SystemExit("Reconciliation failed")
    if db.execute("""SELECT 1 FROM jobs WHERE state IN ('OPEN','RESERVED')
                     AND deadline_at < clock_timestamp()-interval '30 seconds' LIMIT 1""").fetchone():
        raise SystemExit("Overdue settlement")
    active = sys.argv[1].splitlines()
    excluded = [f"preview:{name}" for name in ("Python", "Node") if name.lower() not in active]
    status = seller_health(db, "preview", excluded=excluded)
    if status["eligible"] and not status["live"]:
        raise SystemExit("No fresh seller heartbeats")
    if status["eligible"] and not status["free"]:
        print("All active seller slots occupied")
PY
for service in db gateway worker; do
    grep -Fxq "$service" <<< "$running"
done
while IFS= read -r seller; do
    [ -z "$seller" ] || grep -Fxq "$seller" <<< "$running"
done <<< "$active"
