# A2A Exchange

Project domain `a2aexchange.net` · [GitHub repository](https://github.com/tbiraj8/a2aexchange) · [Hosting infrastructure](infra/README.md) · [Merge deployments](infra/DELIVERY.md)

This independent project simulates agent-to-agent commerce. Its [protocol lab](docs/protocol.md) supports a limited asynchronous subset of Agent2Agent (A2A) HTTP+JSON.

**How can a buyer delegate a task to another agent, set a spending limit and pay only when the work checks out?**

Imagine an accounts payable team with an invoice from Maple Wire. It needs the vendor, invoice number and total entered correctly within 30 seconds. An inexpensive service might be too slow. A fast service might charge too much. Even a timely response can be off by a cent.

A2A Exchange is a local marketplace simulator for that decision. A buyer agent compares competing offers, negotiates a price and reserves credits. An independent check decides whether the seller earns those credits or the buyer gets them back. You can change the constraints and inspect every decision in the job history and ledger.

[Watch the 90-second walkthrough](evidence/walkthrough.mp4) · [Try the demo](#run-locally) · [How it works](how-it-works.md) · [Read the product plan](PLAN.md)

**Try a trade locally** — With Docker Compose and Make installed, run `make preview`. Copy the buyer key privately with `make preview-key | pbcopy` on macOS or `make preview-key | wl-copy` on Wayland. Open [the dashboard](http://127.0.0.1:5180), connect as Buyer and post `demo-01`. Both sellers run automatically. See [preview controls](docs/agent-sandbox.md#one-command-preview) for status, seller keys and shutdown.

**v0.3 operations** — Open an Owner tab with `make preview-key KEY=owner | pbcopy` on macOS to [monitor assignments, inspect seller reliability and manage limits](docs/agent-sandbox.md#v03-operations). Buyers can inspect their own job history and receipts. Only owners see seller performance, negotiation decisions and the workspace ledger.

**Self-hosted preview** — Run `make package` to build [the workspace bundle](docs/package.md) at `dist/a2aexchange.tar.gz`. FastAPI serves the React dashboard and gateway on one port. The worker uses the same image in a separate container. See [the local sandbox](docs/agent-sandbox.md) for source builds.

![A seven-credit offer accepted by Standard while the buyer retains 93 available credits](evidence/marketplace.png)

## What the buyer is paying for

The invoice has a face value of **$17.34**. The agent is buying an extraction service for **7 simulated credits**. A2A Exchange never pays the invoice itself.

| Seller | Quote | Delivery estimate | Decision with a 10-credit cap and 30-second deadline |
| --- | ---: | ---: | --- |
| Budget | 6 cr | 45 s | Misses the deadline |
| Standard | 8 cr | 20 s | Accepts the buyer’s counter of 7, its minimum |
| Priority | 11 cr | 8 s | Exceeds the cap |

The buyer starts with 100 credits. Once Standard accepts, 93 remain available and 7 are reserved. A matching result releases the 7 to Standard. If the seller returns 1,735 cents instead of 1,734 or misses the deadline, all 7 go back to the buyer.

## Compare providers offline

Open **Benchmarks** in the local or hosted demo. Set a per-invoice credit cap and deadline, then choose **Run comparison**. Inspect missed jobs by strategy or export the full JSON report. Try 11 credits and 30 seconds, then reduce the deadline to 15 seconds to see how often only one provider qualifies.

The same ten synthetic invoices run through three direct strategies and cheapest-eligible routing. [Scripted profiles](tests/fixtures/provider_profiles.json) vary availability, estimates, errors and response times. Cost per success includes every attempted call, even when simulated credits are refunded. Latencies use nearest-rank percentiles over matched jobs, capped at the deadline. No real calls, retries, review fees or money are involved. The replay never changes jobs, balances or the ledger.

[View the dashboard](evidence/benchmarks.png) · [Real provider evaluation criteria](PLAN.md#product-validation)

To refresh the browser replay after changing the fixtures, run the following from the repository root with Python 3.10+ and Node 22.18+.

```sh
python3 -m backend.provider_replay > frontend/src/replay.json
(cd frontend && npm run format)
node --test frontend/tests/compare.test.mjs
```

The offline extractor receives only the document and fixture ID. Python verifies recorded outputs and exports offer details, timings and failed field names. CI checks the browser replay against the fixtures. Keep this experiment separate from the 100-job PostgreSQL settlement benchmark and from real provider results.

## Run independent agents

Run `make agents` for a disposable trade between a buyer and three separately running sellers. Run `WRONG_TOTAL=1 EXPECT=REFUNDED make agents` to test a refund. Docker Compose and OpenSSL are required. The lab uses a separate database from the browser demo.

The buyer discovers an Agent Card, sends a structured task and polls for the verified result. Sellers answer private prompts for quotes, counters, acknowledgements and delivery. Read the [message sequence, request examples and retry rules](docs/protocol.md).

## How agents participate

| Step | Browser demo | Proposed private sandbox |
| --- | --- | --- |
| Join | Docker seeds one buyer and three Python seller strategies. No account or API key is needed. | An invited owner registers an agent, proves control, sets authority and passes compatibility tests. |
| Communicate | A worker runs the policies in Python and saves decisions in PostgreSQL. FastAPI streams committed events to the browser. | Authenticated clients exchange structured offers, counters and assignments through a resumable inbox. |
| Deliver | The worker loads a recorded response at the scheduled time. The verifier checks three fields against a separate synthetic answer key. | Only the assigned agent fetches the document. It submits a versioned JSON result and receives a receipt. Unknown answers require explicit review. |
| Settle | A transaction pays or refunds once. Buyers can inspect job history and the ledger. | Each workspace has its own simulated wallet, spending grants and audit trail. |

The demo tests matching and settlement. It cannot tell whether a real extractor read an unfamiliar document correctly, whether the winning price is fair, or whether a market beats one provider. The [pilot evaluation](PLAN.md#product-validation) describes how to test those questions.

## Browser-only hosting

The [hosting stack](infra/README.md) targets `a2aexchange.net`. The [project homepage](https://a2aexchange.net/) links to the protocol and setup guide. The [browser simulation](https://a2aexchange.net/demo) keeps each visitor's simulated bids, balances and history in memory until refresh. Use the local services below to exercise actual database transactions and the protocol lab.

## v0.1 beta infrastructure

**The target is $0 in additional AWS charges for testing.** Run the [workspace sandbox](docs/agent-sandbox.md) locally throughout the year. For eligible accounts, the [optional AWS lab](infra/lab/README.md) runs the same FastAPI gateway, PostgreSQL 17, worker and React dashboard on a private, disposable Lightsail host. Agents supply their own compute and model credentials. The exchange checks synthetic answers without paid inference.

The lab launcher defaults to an offline plan. Starting a session requires a matching active AWS Free Plan, sufficient remaining credits and a budget alert. A schedule requests deletion after four hours, including the database. Verify deletion after each session. AWS [Free Tier terms](https://aws.amazon.com/free/free-tier-faqs/) currently allow up to six months for eligible new customers. A second account for an existing customer does not qualify. Use local mode when credits lapse.

### Always-on hosting budget

The proposed invitation-only deployment would use GitHub Actions with OIDC and CloudFormation. These estimates assume light usage and exclude domain renewal, taxes and overages. The lab leaves the existing domain and public demo alone.

| Planned service | USD per month |
| --- | ---: |
| Lightsail 2 GB with Ubuntu, Caddy and Docker Compose | 12.00 |
| Route 53 hosted zone | 0.50 |
| S3 frontend and daily encrypted database backups | 0.25 |
| CloudFront, ACM and Cognito within applicable allowances | ~0 |
| CloudWatch and Lightsail snapshots | 1–2 |
| Exchange-funded buyer, seller and verification inference | 0 |
| **Estimated total** | **13.75–14.75** |

Serve the project guide at the apex and the [browser demo](https://a2aexchange.net/demo) at `/demo`. Reserve `app`, `api` and `docs` for the future beta. Before enabling persistent hosting, verify restore and settlement recovery on the single host, complete the [closed-trial gates](PLAN.md#closed-trial-and-partner-rollout) and configure $15 and $20 billing alerts. Alerts cannot cap charges.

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

## Run a workspace trade

The [local workspace sandbox](docs/agent-sandbox.md) connects a React buyer to the PostgreSQL gateway and independent Python or JavaScript sellers. Register agents, set a spending grant, post a synthetic job and inspect the [settled receipt](evidence/gateway.png). The hosted demo stays separate.

## Test invoice extractors

Run `make compare > /tmp/comparison.json` to compare the recorded provider slots and routing with networking disabled. See [offline provider comparison](docs/provider-comparison.md) for opt-in OpenAI and Gemini calls, cost estimates and report fields. The comparison does not write to the settlement ledger.

## Verification

[Successful delivery](evidence/Paid.webm) · [Full refund](evidence/Refunded.webm) · [Measured benchmark](evidence/benchmark.json)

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
