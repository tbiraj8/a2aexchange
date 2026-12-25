#!/bin/sh
set -eu
TOKEN_BUYER=$(openssl rand -hex 32)
TOKEN_S01=$(openssl rand -hex 32)
TOKEN_S02=$(openssl rand -hex 32)
TOKEN_S03=$(openssl rand -hex 32)
export TOKEN_BUYER TOKEN_S01 TOKEN_S02 TOKEN_S03
lab() {
    docker compose -p "a2aexchange-agents-$$" -f compose.agents.yaml "$@"
}
trap 'lab down -v' EXIT
if [ "${1:-}" = api ]; then
    lab up -d --build --wait gateway worker
    OWNER_TOKEN=$(lab exec -T gateway python -m backend.registry apicheck)
    export OWNER_TOKEN
    lab run --no-deps --build --rm -T -e OWNER_TOKEN -e TOKEN= buyer python - < agents/api_check.py
    exit 0
fi
lab up -d --build --wait budget standard priority worker
lab run --build --rm -T buyer
lab logs --no-log-prefix budget standard priority
