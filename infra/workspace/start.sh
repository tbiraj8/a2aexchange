#!/bin/bash
set -eu
cd "$HOME/exchange"
if [ ! -f .env ]; then
    (umask 077; printf 'COMPOSE_FILE=compose.sandbox.yaml:compose.preview.yaml:compose.trial.yaml\nDB_PASSWORD=%s\nAPP_PASSWORD=%s\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env)
fi
if ! sudo test -f /etc/letsencrypt/live/app.a2aexchange.net/fullchain.pem; then
    sed '/^server {$/,$!d; /^}/q' nginx.conf | sudo tee /etc/nginx/conf.d/workspace.conf >/dev/null
    sudo nginx -t
    sudo systemctl reload nginx
    sudo certbot certonly --webroot -w /var/www/html --non-interactive --agree-tos --register-unsafely-without-email -d app.a2aexchange.net
fi
sudo install -m 644 nginx.conf /etc/nginx/conf.d/workspace.conf
sudo nginx -t
sudo systemctl reload nginx
printf '#!/bin/sh\nsystemctl reload nginx\n' | sudo tee /etc/letsencrypt/renewal-hooks/deploy/workspace >/dev/null
sudo chmod 755 /etc/letsencrypt/renewal-hooks/deploy/workspace
sudo systemctl enable --now certbot.timer
sudo docker compose config -q
sudo docker compose up -d --wait gateway worker
sudo docker compose exec -T gateway python - setup buyer < preview/workspace.py
sudo docker compose up -d --no-deps --wait python node
sudo docker compose exec -T gateway python - wait buyer < preview/workspace.py
