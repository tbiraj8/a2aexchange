#!/usr/bin/env bash
# Install a trusted release archive or build from committed files. Keep all service ports on the host loopback.
set -euo pipefail
cd "$(dirname "$0")/../.."
: "${HOST:?Set HOST to the session Address}" "${SSH_KEY:?Set SSH_KEY to the local private key path}"
[[ "$HOST" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
remote=(-i "$SSH_KEY" -o IdentitiesOnly=yes "ubuntu@$HOST")
if ssh "${remote[@]}" 'test -f exchange/.owner-created'; then
  echo "Reconnecting with existing credentials at http://127.0.0.1:5180"
  exec ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:5180:127.0.0.1:5180 "${remote[@]}"
fi
ssh "${remote[@]}" 'cloud-init status --wait && mkdir -p exchange'
if [[ -n "${EXCHANGE_PACKAGE:-}" ]]; then
  file=compose.yaml
  # Check the trusted CI digest before sending any archive bytes to the lab.
  read -r expected _ < "$EXCHANGE_PACKAGE.sha256"
  actual=$(sh infra/sha256.sh < "$EXCHANGE_PACKAGE")
  if [[ ! "$expected" =~ ^[0-9a-f]{64}$ || "${actual%% *}" != "$expected" ]]; then
    echo "Package checksum mismatch" >&2
    exit 1
  fi
  directory=$(dirname "$EXCHANGE_PACKAGE")
  expected=$(awk '$2 == "tests/fixtures/answers.json" {print $1}' "$EXCHANGE_PACKAGE.sha256")
  actual=$(sh infra/sha256.sh < "$directory/tests/fixtures/answers.json")
  if [[ ! "$expected" =~ ^[0-9a-f]{64}$ || "${actual%% *}" != "$expected" ]]; then
    echo "Answer key checksum mismatch" >&2
    exit 1
  fi
  tar -cf - -C "$directory" tests/fixtures/answers.json | ssh "${remote[@]}" 'cd exchange && tar xf -'
  ssh "${remote[@]}" 'cd exchange &&
    tar -xzf - compose.yaml exchange.tar &&
    sudo docker image load -i exchange.tar && rm exchange.tar &&
    sudo docker compose -f compose.yaml up -d --no-build --wait' < "$EXCHANGE_PACKAGE"
else
  file=compose.sandbox.yaml
  git archive HEAD Dockerfile .dockerignore backend agents/client.py tests/fixtures frontend compose.sandbox.yaml compose.release.yaml |
    ssh "${remote[@]}" 'cd exchange && tar xf - &&
      sudo env COMPOSE_PARALLEL_LIMIT=1 docker compose -f compose.sandbox.yaml up -d --build --wait'
fi
echo "Open http://127.0.0.1:5180 and use the owner key only for local agent registration."
exec ssh -o ExitOnForwardFailure=yes -L 127.0.0.1:5180:127.0.0.1:5180 "${remote[@]}" \
  "cd exchange && sudo docker compose -f $file exec -T gateway python -m backend.registry demo && touch .owner-created && exec sleep infinity"
