#!/bin/bash
set -eu
cd "$HOME/exchange"
if ! test -t 0; then
    echo "Use a private terminal for the privileged rollout checks" >&2
    exit 1
fi
if [ ! -f .env ]; then
    (umask 077; printf 'COMPOSE_FILE=compose.sandbox.yaml:compose.preview.yaml:compose.trial.yaml\nDB_PASSWORD=%s\nAPP_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env)
fi
chmod 600 .env
for key in GATEWAY_PASSWORD WORKER_PASSWORD; do
    if ! grep -q "^${key}=" .env; then
        secret=$(openssl rand -hex 32)
        printf '\n%s=%s\n' "$key" "$secret" >> .env
    fi
done
sudo docker compose config -q
sudo docker compose build gateway
if [ -f .env.cognito ]; then
    sudo docker compose run --rm --no-deps -T gateway python -m backend.cognito check
else
    sudo docker compose run --rm --no-deps -T gateway python -m backend.admin_auth
fi
if ! sudo test -f /etc/letsencrypt/live/app.a2aexchange.net/fullchain.pem; then
    : "${ACME_EMAIL:?Set ACME_EMAIL to the monitored certificate contact}"
    sed '/^server {$/,$!d; /^}/q' nginx.conf | sudo tee /etc/nginx/conf.d/workspace.conf >/dev/null
    sudo nginx -t
    sudo systemctl reload nginx
    sudo certbot certonly --webroot -w /var/www/html --non-interactive --agree-tos --email "$ACME_EMAIL" -d app.a2aexchange.net
fi
sudo install -m 644 nginx.conf /etc/nginx/conf.d/workspace.conf
sudo nginx -t
sudo systemctl reload nginx
printf '#!/bin/sh\nsystemctl reload nginx\n' | sudo tee /etc/letsencrypt/renewal-hooks/deploy/workspace >/dev/null
sudo chmod 755 /etc/letsencrypt/renewal-hooks/deploy/workspace
sudo systemctl enable --now certbot.timer
sudo docker compose up -d --wait db
sudo docker compose exec -T db sh < init.sh
sudo docker compose run --rm --no-deps migrate
sudo docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d exchange < roles.sql
sudo docker compose up -d --wait --no-build gateway worker
active=$(sudo docker compose exec -T gateway python - setup buyer < preview/workspace.py)
if [ -f .env.cognito ]; then
    sudo docker compose exec -T gateway python -m backend.cognito setup
fi
for seller in python node; do
    if grep -qx "$seller" <<< "$active"; then
        sudo docker compose up -d --no-deps --wait "$seller"
    else
        sudo docker compose stop "$seller"
    fi
done
sudo docker compose exec -T gateway python - wait buyer < preview/workspace.py
for script in alert verify-restore backup check; do
    sudo install -o root -g root -m 700 "$script.sh" "/usr/local/sbin/a2a-$script"
done
sudo install -o root -g root -m 644 cron /etc/cron.d/a2a-workspace
if [ -f .env.cognito ]; then
    echo "Open the workspace in two separate browser profiles. Sign in as owner and operator and leave both dashboards open."
    sudo docker compose exec -T gateway python -m backend.cognito verify
else
    python3 admin_smoke.py
fi
echo "Workspace rollout verified"
