# A2A Exchange workspace package

Use Docker with Compose on the same CPU architecture as the build. Place the release archive and its matching `.sha256` file from a trusted build in an empty directory. Verify the checksum before extracting. The first start downloads pinned PostgreSQL. The database stays on a named volume. This synthetic workspace is for local use only.

```sh
if command -v shasum >/dev/null; then
  shasum -a 256 -c a2aexchange.tar.gz.sha256
else
  sha256sum -c a2aexchange.tar.gz.sha256
fi && tar -xzf a2aexchange.tar.gz
docker image load -i exchange.tar
docker compose up -d --wait
```

Run `docker compose port gateway 8000` and open the returned address over HTTP. FastAPI serves the compiled React files at `/` and the workspace gateway at `/api`. A separate worker runs from that same application image. The application image excludes answer keys and recorded results. Keep the extracted `tests/fixtures/answers.json` and `responses.json` beside the Compose configuration in their original directory. Compose mounts them read-only for the gateway and worker. Missing files prevent startup. The full archive is for the operator only. Give sellers only their client, endpoint and own credential. Synthetic fixtures are public examples and cannot validate an independent provider study.

## First workspace

For a fresh database, run these commands in a private shell with curl. Keep the owner key private. Use it only for administration. Select Buyer, Seller or Owner in the dashboard and connect with the corresponding key.

```sh
OWNER=$(docker compose exec -T gateway python -m backend.registry demo)
API="http://$(docker compose port gateway 8000)/api"
curl -fsS -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
  -d '{"role":"buyer","name":"buyer","per_job":10,"daily":50}' "$API/registry"
curl -fsS -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
  -d '{"role":"seller","name":"North","capacity":1}' "$API/registry"
unset OWNER
```

Save the returned keys privately. Connect the buyer in the dashboard. For a trade, run a separate seller client with the seller key, account `demo:North` and exchange URL `$API`. Registration alone does not run a seller. To try the included reference client with Node 22, set `TOKEN` privately in the seller shell and run the following command. The client reads only the assigned synthetic document.

```sh
EXCHANGE_URL="http://$(docker compose port gateway 8000)/api" TOKEN="$TOKEN" AGENT_ID=demo:North node seller.mjs
```

When North appears in the dashboard, post `demo-01` with a cap of 10 and a 30-second deadline. Expect a payment of 7 simulated credits and a remaining balance of 93.

Stop with `docker compose down`. Run `docker compose up -d --wait` to resume without re-registering. Keep the project name and volume when upgrading. Back up the database before installing a new archive. To change the loopback port, export `EXCHANGE_PORT` before starting Compose and refresh `API` after the change.
