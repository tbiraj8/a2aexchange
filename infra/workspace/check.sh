#!/bin/bash
# Run as root on the dedicated host. Emit no credentials or job data.
set -euo pipefail
cd /home/ubuntu/exchange
trap 'logger -p daemon.err -t a2a-workspace "Workspace health check failed at line $LINENO"' ERR
curl -fsS --max-time 8 --resolve app.a2aexchange.net:443:127.0.0.1 https://app.a2aexchange.net/api/ready >/dev/null
test "$(docker compose ps --status running --services | wc -l)" -eq 5
docker compose exec -T gateway python - <<'PY'
from backend.controls import reconcile_workspace
from backend.main import connect
from backend.registry import discover
with connect() as db:
    report = reconcile_workspace(db, "preview")
    if not report["ok"] or report["accounts_checked"] < 3:
        raise SystemExit("Reconciliation failed")
    if db.execute("""SELECT 1 FROM jobs WHERE state IN ('OPEN','RESERVED')
                     AND deadline_at < clock_timestamp()-interval '30 seconds' LIMIT 1""").fetchone():
        raise SystemExit("Overdue settlement")
    if not discover(db, "preview"):
        raise SystemExit("No available sellers")
PY
