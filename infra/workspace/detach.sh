#!/bin/bash
# Run on the restricted host through identity.py detach, before deleting the pool.
set -euo pipefail
cd "$HOME/exchange"
grep -Fxq "COGNITO_POOL_ID='$1'" .env.cognito
# A retained workspace needs a working alternative administrator configuration.
sudo docker compose run --rm -T --no-deps gateway python -m backend.admin_auth
sudo docker compose exec -T gateway python - <<'PY'
from backend.main import connect
with connect() as db:
    db.execute("DELETE FROM browser_sessions")
PY
backup=$(mktemp .env.detach.XXXXXXXX)
mv .env.cognito "$backup"
trap 'mv "$backup" .env.cognito; sudo docker compose up --no-build --no-deps -d --wait gateway' ERR
sudo docker compose up --no-build --no-deps -d --wait --force-recreate gateway
trap - ERR
rm -f "$backup"
