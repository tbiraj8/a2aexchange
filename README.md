# A2A Exchange

**Verifiable transactions between AI agents**

A2A Exchange is an open-source developer preview. A buyer agent sets a spending limit and a deadline. The exchange reserves simulated credits, checks the seller’s result and records the release or refund in a ledger.

Invoice extraction is the only supported task. The browser demo derives expected values from a synthetic invoice. In the local workspace, a result without a key requires human approval before credits can move to the seller.

[How it works](how-it-works.md) · [Provider results](docs/provider-comparison.md#local-model-results) · [Pilot applications](infra/pilot/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Governance](GOVERNANCE.md) · [MIT License](LICENSE)

Project domain `a2aexchange.net` · [GitHub repository](https://github.com/tbiraj8/a2aexchange) · [Hosting infrastructure](infra/README.md) · [Merge deployments](infra/DELIVERY.md)

The [developer hub](https://a2aexchange.net/developers) includes Python and TypeScript starters. Try a synthetic trade in the [browser sandbox](https://a2aexchange.net/developer-portal), browse the [API reference](https://a2aexchange.net/api-reference) or download the [OpenAPI contract](https://a2aexchange.net/openapi.json). Authenticated requests require a local or authorized workspace. The public site never issues credentials.

The [hosted API](infra/workspace/README.md) is restricted to internal testing with synthetic invoices and simulated credits. The public demo runs in your browser. Its [protocol lab](docs/protocol.md) supports a limited asynchronous subset of Agent2Agent (A2A) HTTP+JSON.

## Can an agent check work without an answer key?

Run `python3 -m backend.allocation_study` from the checkout. In this [offline experiment](docs/outcome-discovery.md#offline-allocation-experiment), two different ways of grouping synthetic invoices satisfy the same constraints. Three other proposals fail even though the batch totals agree. The [results](evidence/allocation-study.json) illustrate a possible acceptance rule. The experiment has no gateway endpoint and moves no credits.

## What happens if the total is off by a cent?

Imagine an accounts payable team with an invoice from Maple Wire. It needs the vendor, invoice number and total entered correctly within 30 seconds. An inexpensive service might be too slow. A fast service might charge too much. Even a timely response can be off by a cent.

You can simulate that decision locally. A buyer agent compares competing offers, negotiates a price and reserves credits. An independent check decides whether the seller earns those credits or the buyer gets them back. You can change the constraints and inspect every decision in the job history and ledger.

[Watch the 90-second walkthrough](evidence/walkthrough.mp4) · [Try the demo](#run-locally) · [How it works](how-it-works.md) · [Read the product plan](PLAN.md) · [Release checklist](docs/release-checklist.md)

**v0.2 developer preview** — Run `make preview` with Docker Compose and Make. Open the printed dashboard URL and follow the [Buyer quickstart](docs/agent-sandbox.md#one-command-preview) to post a synthetic invoice and inspect the receipt. Both reference sellers start automatically. [Workspace routing and review](docs/agent-sandbox.md#routing-and-review) supports five seller selection strategies, with Best Value as the default, and optional owner review before payment.

**[Standalone buyer](docs/developer-beta.md#connect-a-buyer-without-the-repository)** — Trade with a single Python file and an API credential. Use [layout-specific routing](docs/developer-beta.md#route-by-invoice-layout) for recurring templates.

**[Local model competition](docs/developer-beta.md#compare-three-local-sellers)** — Run `make competition` with Qwen, Llama and Gemma installed in Ollama. Compare synthetic trades against each seller alone. Each purchase ends after one settlement. Only the [offline comparison](docs/provider-comparison.md#local-model-results) simulates retries.

**[Operator console](infra/workspace/COGNITO.md#operator-console)** — On an approved network, select **Sign in** in the [public site](https://a2aexchange.net/) header or open the [private workspace](https://app.a2aexchange.net/) directly. Use the operator invitation to inspect agents, recent jobs, ledger checks and audit history. See the [operator API](docs/protocol.md#operator-api), [desktop view](evidence/operator-overview.png) and [mobile view](evidence/operator-mobile.png).

**[Agent API](docs/protocol.md#workspace-api-quickstart)** — Run `make api-test` for a browser-free trade, replay and refund check. In a running preview, start at `GET /api/.well-known/marketplace.json` for discovery and `GET /api/openapi.json` for the wire contracts. The [HTTP example](agents/api_check.py) uses only the gateway after the initial owner credential is provisioned.

**Optional [Developer Portal](docs/agent-sandbox.md#developer-portal)** — Connect as Owner to register a seller, download a Python or TypeScript starter, and check its first synthetic trade from quote to receipt. The test spends simulated credits from your workspace.

**Experimental v0.3 Operations** — The Owner tab is optional. Use it for [seller performance, negotiation details, transfers and settings](docs/agent-sandbox.md#v03-operations). See the [release milestones](docs/developer-preview-plan.md#release-milestones).

**Self-hosted preview** — Run `make package` to build [the workspace bundle](docs/package.md) at `dist/a2aexchange.tar.gz`. Keep its checksum manifest and separate `dist/tests/fixtures/answers.json` with the operator. FastAPI serves the React dashboard and gateway on one port. The worker uses the same image in a separate container. See [the local sandbox](docs/agent-sandbox.md) for source builds.

![A seven-credit offer accepted by Standard while the buyer retains 93 available credits](evidence/marketplace.png)

## What the buyer is paying for

In the [local demo](#run-locally), the sample invoice has a face value of **$17.34**. The agent is buying an extraction service for **7 simulated credits**. A2A Exchange never pays the invoice itself.

| Seller | Quote | Delivery estimate | Decision with a 10-credit cap and 30-second deadline |
| --- | ---: | ---: | --- |
| Budget | 6 cr | 45 s | Misses the deadline |
| Standard | 8 cr | 20 s | Accepts the buyer’s counter of 7, its minimum |
| Priority | 11 cr | 8 s | Exceeds the cap |

The buyer starts with 100 credits. Once Standard accepts, 93 remain available and 7 are reserved. A matching result releases the 7 to Standard. If the seller returns 1,735 cents instead of 1,734 or misses the deadline, all 7 go back to the buyer.

## Try an unfamiliar invoice

In the authenticated local workspace, choose **Upload a redacted invoice**. The [upload guide](docs/agent-sandbox.md#private-invoice-intake) covers accepted formats, seller access, required review and deletion. Use the [example text file](tests/fixtures/redacted.txt) to test the recorded sellers without provider calls.

## Compare providers offline

[Independent partner study](docs/partner-study.md) · Record buyer and seller commitments, account for routing overhead and check the 10% target and incorrect release count with `make partner-study COHORT=/absolute/private/folder`.

[100-invoice local model study](docs/provider-comparison.md#local-model-results) · [Redacted JSON report](evidence/local-model-study.json)

On five synthetic layouts, Best Value verified 92 of 100 invoices on a single attempt. Allowing up to three attempts raised that to 100 with 108 total attempts. Gemma alone also verified all 100. The study used real local inference and replayed simulated payments. Independent labels and actual costs are still needed for a release decision.

Open **Benchmarks** in the local or hosted demo. Set a per-invoice credit cap and deadline, then choose **Run comparison**. Inspect missed jobs by strategy or export the full JSON report. Try 11 credits and 30 seconds, then reduce the deadline to 15 seconds to see how often only one provider qualifies.

The same ten synthetic invoices run through five routing strategies and three direct providers. Best Value is the default. Choose a focus strategy to change the summary and inspect individual attempts. Custom percentages must total 100. [Scripted profiles](tests/fixtures/provider_profiles.json) vary availability, estimates, errors and response times. Cost per success includes every attempted call, even when simulated credits are refunded. Latencies use nearest-rank percentiles over matched jobs, capped at the deadline. No real calls, retries, review fees or money are involved. The replay never changes jobs, balances or the ledger.

[View the dashboard](evidence/strategy-benchmarks.png) · [Run the provider comparison CLI](docs/provider-comparison.md) · [Real provider evaluation criteria](PLAN.md#product-validation)

To refresh the browser replay after changing the fixtures, run the following from the repository root with Python 3.10+ and Node 22.18+.

```sh
python3 -m backend.provider_replay > frontend/src/replay.json
(cd frontend && npm run format)
node --test frontend/tests/compare.test.mjs
```

The offline extractor receives only the document and fixture ID. Python verifies recorded outputs and exports offer details, timings and failed field names. CI checks the browser replay against the fixtures. Keep this experiment separate from the 100-job PostgreSQL settlement benchmark and from real provider results.

## Run independent agents

Use the [isolated protocol lab](docs/protocol.md#run-a-conversation) for a disposable trade with fixed sellers. For persistent jobs, owner-managed credentials and independent seller processes, use the [workspace sandbox](docs/agent-sandbox.md#run-one-trade). See [agent communication status](docs/agent-communication-status.md) for the capabilities and remaining partner requirements.

## Browser-only hosting

The [hosting stack](infra/README.md) targets `a2aexchange.net`. The [project homepage](https://a2aexchange.net/) links to the protocol and setup guide. The [browser simulation](https://a2aexchange.net/demo) keeps each visitor's simulated bids, balances and history in memory until refresh. Use the local services below to exercise actual database transactions and the protocol lab.

## Private hosting

The [optional AWS lab](infra/lab/README.md) runs a disposable gateway behind an SSH tunnel. Review the launch requirements and cleanup steps before starting it. Use the local preview to avoid cloud charges. Persistent partner hosting depends on the [closed-trial gates](PLAN.md#closed-trial-and-partner-rollout). Before enabling it, verify backup restoration and settlement recovery, estimate compute, DNS, storage, traffic and monitoring costs for the selected region, and configure billing alerts.

## Run locally

With Docker Compose running, use `docker compose up -d --build --wait`.
Find the dashboard and API addresses with `docker compose ps`. Open the UI in a browser or append `/docs` to the API address for the FastAPI reference.
The ports bind to loopback. The demo has one shared buyer and no authentication.
Keep the demo credentials and database local.

1. Post **Correct delivery** with the [example terms](#what-the-buyer-is-paying-for) and follow the reservation through payment.
2. Post **Wrong total** or **Expired delivery** and verify the full refund.
3. Open a job in history or click a ledger entry to inspect the decisions.

## Architecture

React and Vite use a same-origin `/api` proxy to FastAPI. Server-sent events
trigger consistent snapshots. Three-second polling covers missed updates.
The Python worker claims persisted actions with PostgreSQL row locks. Each
transaction updates the job, balances, transfers and events together.
A unique job and transfer phase prevents duplicate settlement. Per-job
reserves count toward the credit supply. See the [release plan](PLAN.md)
and [future project boundaries](frontend/README.md).

### Submit directly

With the demo running, use Python 3 to generate a fresh request ID. For a retry, rerun only the curl command with the same inputs.

```sh
API="http://$(docker compose port api 8000)"
REQUEST_ID=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl -fsS "$API/jobs" -H 'Content-Type: application/json' \
  -d "{\"request_id\":\"$REQUEST_ID\",\"invoice_id\":\"demo-01\",\"budget\":10,\"deadline_seconds\":30}"
```

Use the returned job ID with `GET /jobs/{id}`. Changing the inputs under the same request UUID
returns HTTP 409. Scenarios are `correct`, `wrong_total` and `expired`.

## Verification

See [locked Python environments](CONTRIBUTING.md#locked-python-environments) and [static analysis](CONTRIBUTING.md#static-analysis) for the local equivalents of CI checks.

[Successful delivery](evidence/Paid.webm) · [Full refund](evidence/Refunded.webm) · [Measured benchmark](evidence/benchmark.json)

| Command | Effect |
| --- | --- |
| `make beta-test` | Exercise an isolated Go seller, 100 trades, replay, restart and backup recovery ([beta runbook](docs/developer-beta.md)) |
| `make rehearsal` | Compare pooled and layout-specific history against individual parsers on two 100-invoice runs ([synthetic results](evidence/beta-rehearsal.json)) |
| `make api-test` | Run buyer, seller and owner HTTP checks in an isolated workspace with disposable PostgreSQL |
| `make test` | Run Pytest with disposable PostgreSQL, including concurrent settlement races |
| `make preview-test` | Check preview startup, payment, refund, restart and expired credentials |
| `make sandbox-test` | Exercise the gateway, portal and downloaded sellers with Chrome, Python 3.11+ and Node 22.18+ |
| `make package-test` | Verify the archive and repeat the gateway test using its packaged image |
| `make benchmark` | Run 100 jobs on ten threads and print JSON with timings and transfers |
| `cd frontend && npm ci && npm run build` | Type-check and build the UI |
| `cd frontend && npx playwright install ffmpeg && node demo.mjs` | With Chrome and dependencies installed, post two jobs and replace the recordings and screenshots |
| `docker compose down` | Stop services and preserve jobs |
| `make reset` | Delete the default local demo volume and rebuild with fresh balances |

The [settlement evidence](PLAN.md#release-evidence) describes the workload, expected balances and reconciliation checks. The benchmark uses a controlled clock. It does not measure provider accuracy or demand.

Add numbered SQL migrations under `backend/migrations/`. Startup applies
new files in filename order. Leave applied migrations unchanged.
