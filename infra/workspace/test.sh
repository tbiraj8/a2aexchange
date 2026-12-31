#!/bin/bash
# Run from the repository root. No published ports or host credentials.
set -euo pipefail
COMPOSE_PROJECT_NAME="trial-test-$(openssl rand -hex 6)"
export COMPOSE_PROJECT_NAME
export COMPOSE_FILE=compose.sandbox.yaml:compose.preview.yaml:infra/workspace/compose.trial.yaml:infra/workspace/compose.test.yaml
for key in DB_PASSWORD APP_PASSWORD GATEWAY_PASSWORD WORKER_PASSWORD; do
    value=$(openssl rand -hex 32)
    export "$key=$value"
done
fixture=$(mktemp -d)
cleanup() {
    if [ -n "${proxy:-}" ]; then docker stop "$proxy" >/dev/null; fi
    docker compose down -v
    rm -f "$fixture/key" "$fixture/fullchain.pem" "$fixture/privkey.pem" "$fixture/default.conf"
    rmdir "$fixture"
}
trap cleanup EXIT
openssl genrsa -out "$fixture/key" 2048 2>/dev/null
ADMIN_MFA_PUBLIC_KEY="$(openssl rsa -in "$fixture/key" -pubout 2>/dev/null)"
export ADMIN_MFA_PUBLIC_KEY
export ADMIN_MFA_ISSUER=https://issuer.example ADMIN_MFA_AUDIENCE=exchange-admin
export ADMIN_MFA_SUBJECTS='{"platform:operator":"user1","preview:owner":"user2"}'
database_sql() {
    docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d exchange
}
trade() {
    docker compose exec -T -e DISPOSABLE_DB=yes gateway python - "$1" < infra/workspace/test_refund.py
}
restore_dump() {
    docker compose exec -T db pg_dump -U postgres -Fc exchange | bash infra/workspace/verify-restore.sh
}
docker compose build gateway
docker compose run --rm -T --no-deps gateway python -m backend.admin_auth
if docker compose run --rm -T --no-deps -e ADMIN_MFA_PUBLIC_KEY=bad gateway python -m backend.admin_auth; then
    exit 1
fi
docker compose up -d --wait db
for pass in 1 2; do
    docker compose exec -T db sh < infra/workspace/init.sh
    docker compose run --rm --no-deps migrate
    database_sql < infra/workspace/roles.sql
    if [ "$pass" = 1 ]; then
        docker compose up -d --no-build --wait --wait-timeout 60 gateway worker
        docker compose exec -T gateway python - setup buyer < preview/workspace.py
        trade payment
        docker compose stop worker gateway
        database_sql <<'SQL'
GRANT DELETE ON audit_events TO exchange_gateway;
GRANT UPDATE (token_hash) ON principals TO exchange_worker;
GRANT CREATE ON SCHEMA public TO exchange_worker;
SQL
    fi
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
    assert db.execute("SELECT credits FROM accounts WHERE id='preview:buyer'").fetchone()["credits"] == 93
    assert db.execute("SELECT count(*) AS n FROM jobs WHERE state='PAID'").fetchone()["n"] == 1
    history = db.execute("""SELECT has_table_privilege(current_user, 'migrations', 'SELECT')
                            AS readable""").fetchone()
    assert history["readable"] == (sys.argv[1] == "gateway")
    if sys.argv[1] == "worker":
        assert not db.execute("""SELECT has_column_privilege(current_user, 'principals',
            'token_hash','UPDATE') AS stale""").fetchone()["stale"]
    if sys.argv[1] == "gateway":
        db.execute("""INSERT INTO browser_sessions(session_hash,account,binding,confirmed_at,expires_at) VALUES
                   ('test','preview:owner','fixture',NULL,now()+interval '1 minute')""")
        db.execute("UPDATE browser_sessions SET confirmed_at=now(), expires_at=now() WHERE session_hash='test'")
        assert not db.execute("""SELECT has_column_privilege(current_user, 'browser_sessions',
            'authenticated_at','UPDATE') AS unsafe""").fetchone()["unsafe"]
        db.execute("DELETE FROM browser_sessions WHERE session_hash='test'")
    else:
        assert not db.execute("""SELECT has_table_privilege(current_user, 'browser_sessions',
            'SELECT,INSERT,UPDATE,DELETE') AS unsafe""").fetchone()["unsafe"]
    assert not awards_block_reason(db, "preview")
    assert reconcile_workspace(db, "preview")["ok"]
    record_audit(db, actor="system", workspace="preview", action="test", target="trial")
    assert not db.execute("""SELECT has_table_privilege(current_user, 'audit_events',
        'UPDATE,DELETE,TRUNCATE,TRIGGER') OR has_schema_privilege(current_user,'public','CREATE')
        OR has_table_privilege(current_user,'migrations','INSERT') AS unsafe""").fetchone()["unsafe"]
PY
done
# Test the TLS proxy in the gateway network namespace without host ports.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=app.a2aexchange.net \
    -keyout "$fixture/privkey.pem" -out "$fixture/fullchain.pem" 2>/dev/null
sed 's/127.0.0.1:5180/127.0.0.1:8000/' infra/workspace/nginx.conf > "$fixture/default.conf"
proxy=$(docker run --rm -d --network "container:$(docker compose ps -q gateway)" \
    -v "$fixture/default.conf:/etc/nginx/conf.d/default.conf:ro" \
    -v "$fixture/fullchain.pem:/etc/letsencrypt/live/app.a2aexchange.net/fullchain.pem:ro" \
    -v "$fixture/privkey.pem:/etc/letsencrypt/live/app.a2aexchange.net/privkey.pem:ro" \
    "$(awk '/^FROM nginx/{print $2}' frontend/Dockerfile)")
cat "$fixture/fullchain.pem" "$fixture/key" | docker compose exec -T -e DISPOSABLE_DB=yes gateway \
    python -c "$(cat infra/workspace/check_test_admin.py)"
trade refund
docker compose stop worker
trade overdue
restore_dump | grep -F "Restored overdue holds refunded: 1"
database_sql <<'SQL'
UPDATE accounts SET credits=credits+1 WHERE id='preview:buyer';
SQL
if rejected=$(restore_dump 2>&1); then
    echo "Inconsistent dump accepted" >&2
    exit 1
fi
grep -F "Restored workspace failed reconciliation" <<< "$rejected"
