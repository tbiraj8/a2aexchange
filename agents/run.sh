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
lab up -d --build --wait budget standard priority worker
lab run --build --rm -T buyer
lab logs --no-log-prefix budget standard priority
