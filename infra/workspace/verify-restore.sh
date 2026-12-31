#!/bin/bash
# Feed the custom-format dump on stdin. No production credentials or volumes.
set -euo pipefail
db_image=$(docker compose images -q db)
app_image=$(docker compose images -q gateway)
test -n "$db_image" && test -n "$app_image"
instance=$(docker run --rm -d --network none -e POSTGRES_HOST_AUTH_METHOD=trust "$db_image")
trap 'docker stop -t 5 "$instance" >/dev/null' EXIT
for attempt in {1..60}; do
    if docker exec "$instance" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then
        break
    fi
    sleep 1
done
docker exec -i "$instance" pg_restore --exit-on-error --no-owner --no-privileges -U postgres -d postgres
docker run --rm -i --network "container:$instance" \
    -v "$PWD/tests/fixtures/answers.json:/app/tests/fixtures/answers.json:ro" \
    -v "$PWD/tests/fixtures/responses.json:/app/tests/fixtures/responses.json:ro" \
    -e DATABASE_URL=postgresql://postgres@127.0.0.1/postgres "$app_image" python - <<'PY'
from backend.main import connect
from backend.controls import reconcile_workspace
from backend.market import advance

with connect() as db:
    report = reconcile_workspace(db, "preview")
    if not report["ok"] or report["accounts_checked"] < 3:
        raise SystemExit("Restored workspace failed reconciliation")
    overdue = db.execute("""SELECT id FROM jobs WHERE state='RESERVED'
        AND deadline_at <= clock_timestamp() AND review_until IS NULL""").fetchall()
    for row in overdue:
        advance(db, row["id"])
        state = db.execute("SELECT state FROM jobs WHERE id=%s", (row["id"],)).fetchone()
        if state["state"] != "REFUNDED":
            raise SystemExit("Overdue hold recovery failed")
    if overdue:
        if not reconcile_workspace(db, "preview")["ok"]:
            raise SystemExit("Recovery reconciliation failed")
        print("Restored overdue holds refunded:", len(overdue))
PY
