# AgentExchange

A buyer agent negotiates with three scripted sellers, reserves simulated
credits, then pays only after an exact match on vendor, invoice ID and total.
The local demo uses ten synthetic invoices and recorded responses. It needs
no API key or payment provider.

[90-second walkthrough](evidence/walkthrough.mp4) · [Payment](evidence/Paid.webm) · [Refund](evidence/Refunded.webm) · [Benchmark data](evidence/benchmark.json)

![AgentExchange during a seven-credit reservation](evidence/marketplace.png)

## Run locally

With Docker Compose running, use `docker compose up -d --build --wait`.
Open the [React dashboard](http://127.0.0.1:5173) or [FastAPI docs](http://127.0.0.1:8000/docs).
The ports bind to loopback. The demo has one shared buyer and no authentication.
Keep the demo credentials and database local.

1. Post **Correct delivery** with 10 credits and 30 seconds. Budget quotes 6
   but needs 45 seconds. Priority quotes 11. Standard accepts a counter of 7
   because that meets its private floor. The buyer has 93 available and 7 in
   reserve until verification. Delivery takes about 20 seconds.
2. Post **Wrong total**. The seller is one cent off. The ledger shows a full
   refund, leaving the buyer at 93 and Standard at 7 after both jobs.
3. Try **Expired delivery** for a timeout refund. A 7-credit cap excludes
   Standard before negotiation. A 60-second deadline admits Budget.
4. Reopen a job in history or click a ledger entry to inspect its decisions.

## Architecture

React and Vite use a same-origin `/api` proxy to FastAPI. Server-sent events
trigger consistent snapshots. Three-second polling covers missed updates.
The Python worker claims persisted actions with PostgreSQL row locks. Each
transaction updates the job, balances, transfers and events together.
A unique job and transfer phase prevents duplicate settlement. Per-job
reserves count toward the credit supply. See the [release plan](PLAN.md)
and [future project boundaries](frontend/README.md).

### Submit directly

```sh
curl -s http://127.0.0.1:8000/jobs \
  -H 'Content-Type: application/json' \
  -d '{"request_id":"bb79b498-f387-41cc-b6f7-889bfb4c97bd","invoice_id":"demo-01","budget":10,"deadline_seconds":30}'
```

Use the returned ID with `GET /jobs/{id}`. Retry with the same request UUID
and inputs to retrieve the original job. Changing the inputs under that UUID
returns HTTP 409. Scenarios are `correct`, `wrong_total` and `expired`.

## Verification

| Command | Effect |
| --- | --- |
| `make test` | Run Pytest with disposable PostgreSQL, including concurrent settlement races |
| `make benchmark` | Run 100 jobs on ten threads and print JSON with timings and transfers |
| `cd frontend && npm ci && npm run build` | Type-check and build the UI |
| `cd frontend && npx playwright install ffmpeg && node demo.mjs` | With Chrome and dependencies installed, post two jobs and replace the recordings and screenshots |
| `docker compose down` | Stop services and preserve jobs |
| `make reset` | Delete the default local demo volume and rebuild with fresh balances |

The local ARM64 Docker benchmark used PostgreSQL 17, Python 3.13, seed 42 and
a controlled clock. Three runs each produced a 90% match rate, 60 payments,
30 refunds, 10 unmatched jobs and 180 transfers. The saved run measured a
**42.22 ms** median from submission to committed reservation across 90 matches.
This measures processing with simulated waits skipped. Live jobs include
the quote review interval. Ledger replay verified zero negative balances,
zero duplicate payouts, zero open reserves and all 1,000 credits conserved.
The workload uses scripted sellers and does not measure market demand.

Add numbered SQL migrations under `backend/migrations/`. Startup applies
new files in filename order. Leave applied migrations unchanged.
