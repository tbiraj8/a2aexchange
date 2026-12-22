# AgentExchange

A local marketplace for synthetic invoice extraction. The first milestone persists
jobs in PostgreSQL. Jobs remain `OPEN` until the bidding worker is implemented.
See [PLAN.md](PLAN.md) for the remaining milestones.

See the [React dashboard contract](frontend/README.md) for UI integration and future project boundaries.

## Run locally

Start Docker Desktop or Docker Engine with Compose, then run
`docker compose up --build -d`. Open [API docs](http://127.0.0.1:8000/docs)
to inspect the seeded invoices and balances. No API keys are needed.

```sh
curl -s http://127.0.0.1:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{"request_id":"bb79b498-f387-41cc-b6f7-889bfb4c97bd","invoice_id":"demo-01","budget":10,"deadline_seconds":30}'
```

Use the returned `id` with `GET /jobs/{id}`, or browse `GET /jobs`.
Repeat the same request to retrieve the original job and deadline.
Use a new request UUID for each new job. Changing the payload for an existing
request returns HTTP 409. The optional scenario is `correct`, `wrong_total`,
or `expired` and is stored for future delivery processing.

## Development

- `make test` builds and runs Pytest with a separate disposable PostgreSQL volume.
- `docker compose down` stops the app and preserves local jobs.
- `make reset` deletes the default local AgentExchange database volume and starts a fresh demo.
- Add numbered SQL migrations under `backend/migrations/`. Startup applies new
  files in filename order. Leave applied migrations unchanged.

The database password in Compose is for this local demo only. The API listens
on host loopback and the database has no published port.
