# React dashboard contract

The planned UI is a separate React + TypeScript project. Use Vite for the
browser build and keep its package manifest, lockfile and component tests
inside this directory. The dashboard is still planned. The API is runnable now.

## Request flow

1. Fetch `GET /invoices`, `GET /balances` and `GET /jobs` on page load.
   The invoice selector uses a fixture key such as `demo-01`. The printed
   invoice number belongs to the document being extracted.
2. Generate a request ID with `crypto.randomUUID()` per submission. Send
   `POST /jobs` using the [example body](../README.md). Disable the submit
   button while pending. Reuse the ID and body if the connection drops.
3. Render the returned job. Use its server-generated ID for
   `GET /jobs/{id}`. Show field errors for HTTP 422. For HTTP 409, fetch
   history before starting a new submission.
4. Once the worker and event stream ship, subscribe to
   `GET /jobs/{id}/events` with EventSource. Refresh job and balance snapshots
   after changes and on reconnect. Close subscriptions when switching jobs.
   Never calculate settlement or move credits in the browser.

## Independent deployment

Keep HTTP calls in one typed client. Validate types against FastAPI's
`/openapi.json` in CI when the frontend is added. Use a relative `/api` prefix.
The development proxy should strip that prefix and forward requests to
`http://127.0.0.1:8000`. Production routing must do the same.

A possible AWS layout uses Route 53 to resolve the app hostname to CloudFront.
CloudFront serves the static React build from a private S3 origin and sends
`/api/*` to a separate API origin with caching disabled. Strip the prefix
before forwarding. Allow POST and preserve streaming responses. Only backend
services connect to PostgreSQL.

## Future project boundaries

| Project | Owns |
| --- | --- |
| UI | React, browser tests, static build |
| Backend | FastAPI, worker, policies, settlement, OpenAPI contract |
| Database | Versioned migrations, seed tooling and migration tests |
| Infrastructure | Network, database provisioning, service hosting, CDN and DNS |

Split repositories when each project has a repeatable build and independent
release process. Move migration execution out of API startup before splitting
the database project. Apply backward-compatible schema changes before deploying
dependent services. Keep Route 53 in infrastructure unless DNS needs a separate
owner or deployment lifecycle.
