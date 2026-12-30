#!/bin/bash
# Run from the repository root. No published ports or host credentials.
set -euo pipefail
export COMPOSE_PROJECT_NAME="trial-test-$(openssl rand -hex 6)"
export COMPOSE_FILE=compose.sandbox.yaml:compose.preview.yaml:infra/workspace/compose.trial.yaml:infra/workspace/compose.test.yaml
for key in DB_PASSWORD APP_PASSWORD GATEWAY_PASSWORD WORKER_PASSWORD; do
    export "$key=$(openssl rand -hex 32)"
done
trap 'docker compose down -v' EXIT
docker compose build gateway
docker compose up -d --wait db
for pass in 1 2; do
    docker compose exec -T db sh < infra/workspace/init.sh
    docker compose run --rm --no-deps migrate
    docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d exchange < infra/workspace/roles.sql
done
docker compose up -d --no-build --wait --wait-timeout 60 gateway worker
docker compose exec -T gateway python - setup buyer < preview/workspace.py
for service in gateway worker; do
    docker compose exec -T "$service" python - "$service" <<'PY'
import sys
from backend.main import connect
from backend.controls import awards_block_reason, record_audit, reconcile_workspace

with connect() as db:
    assert db.execute("SELECT current_user").fetchone()["current_user"] == "exchange_" + sys.argv[1]
    assert not awards_block_reason(db, "preview")
    assert reconcile_workspace(db, "preview")["ok"]
    record_audit(db, actor="system", workspace="preview", action="test", target="trial")
    assert not db.execute("""SELECT has_table_privilege(current_user, 'audit_events',
        'UPDATE,DELETE,TRUNCATE,TRIGGER') OR has_schema_privilege(current_user,'public','CREATE')
        OR has_table_privilege(current_user,'migrations','INSERT') AS unsafe""").fetchone()["unsafe"]
PY
done
docker compose exec -T -e DISPOSABLE_DB=yes gateway python - < infra/workspace/test_refund.py
docker compose exec -T db pg_dump -U postgres -Fc exchange | bash infra/workspace/verify-restore.sh
