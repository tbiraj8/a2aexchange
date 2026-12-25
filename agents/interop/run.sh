#!/bin/sh
set -eu
export COMPOSE_PROJECT_NAME="a2a-beta-test-$$"
export EXCHANGE_PORT="${BETA_TEST_PORT:-5197}"
stage=$(mktemp -d)
lab() {
    docker compose -f compose.sandbox.yaml "$@"
}
trap 'lab down -v; rm -rf "$stage"' EXIT
cp agents/interop/buyer.py agents/interop/seller.go "$stage/"
(cd "$stage" && GOPROXY=off GOWORK=off go build -o seller seller.go)
lab up -d --build --wait
python3 agents/interop/check.py "$stage/seller"
# Restore into a separate database and reconcile the restored ledger.
lab exec -T db pg_dump -U postgres -Fc exchange > "$stage/backup"
lab exec -T db createdb -U postgres restored
lab exec -T db pg_restore -U postgres --exit-on-error -d restored < "$stage/backup"
lab exec -T gateway python - <<'PY'
import os
from backend.controls import reconcile_workspace
from backend.main import connect
os.environ["DATABASE_URL"] = os.environ["DATABASE_URL"].rsplit("/", 1)[0] + "/restored"
with connect() as db:
    report = reconcile_workspace(db, "load")
    assert report["ok"] and report["jobs_checked"] == 101
    print("Backup restored and 101 jobs reconciled.")
PY
