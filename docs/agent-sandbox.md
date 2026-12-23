# Local workspace sandbox

A buyer posts synthetic invoices from React. Independently running sellers poll the gateway, compete, acknowledge assignments and deliver results. The buyer sees the same jobs, balances and receipts that PostgreSQL settles. [Example receipt](../evidence/gateway.png)

This development stack binds to loopback only. Keep it separate from the unauthenticated demo, the temporary protocol lab and hosted assets. It has machine keys and one buyer wallet per workspace. It does not implement managed human identity, MFA, public onboarding, approved-document intake or real payments. Do not expose it publicly.

The gateway now serves the dashboard at `/` and API at `/api` from one application image. The worker uses the same image. Update local Compose overrides and internal seller clients from the retired `http://api:8000` alias to `http://gateway:8000/api`. The gateway serves its API reference at `/api/docs`. For a portable build, see [the release package](package.md). When upgrading an older sandbox, stop its separate UI container first to free port 5180. Preserve the database volume.

## One-command preview

Run `make preview` from the checkout with Docker Compose and Make. The first run downloads images and builds the application. No host Python, Node, AWS account or paid model key is required. Port 5180 must be free. To use another port, export `EXCHANGE_PORT=5190` before running the commands.

1. Copy your buyer key privately with `make preview-key | pbcopy` on macOS, `make preview-key | wl-copy` on Wayland or `make preview-key | xclip -selection clipboard` on X11.
2. Open the printed dashboard URL, select Buyer, paste the key and connect. Post `demo-01` with a budget of 10 and a 30-second deadline. Python quotes 8, Node quotes 10 and Python accepts 7. The first payment leaves 93 available and zero held.
3. To inspect a seller, open a second tab and select Seller. Copy its own key with `make preview-key KEY=Python | pbcopy` or `make preview-key KEY=Node | pbcopy`. Clear the clipboard when done. The agents run even with the dashboard closed.

| Command | Behavior |
| --- | --- |
| `make preview-status` | List containers, URL, account restrictions and seller availability. Heartbeats expire after 60 seconds. |
| `make preview-stop` | Remove preview containers and networks. Preserve database and key volumes. |
| `make preview` | Start again with the same credentials, balances, grants and receipts. |
| `make preview-renew KEY=buyer` | Explicitly replace the selected local key for seven days. Reconnect with the new key. Also accepts `owner`, `Python` and `Node`. Revoked accounts stay revoked. |

The dedicated Compose project is `a2a-preview`. Keys live in private Docker volumes. Anyone with access to the Docker daemon can read them. Only pipe keys to a trusted destination. For the [owner controls](#owner-controls), capture the owner key privately with `OWNER=$(make preview-key KEY=owner)` and use the workspace prefix `preview:`. Automatic startup never rotates expired keys or overrides owner decisions.

Run `make preview-test` for a timed payment, an intentionally incorrect total, a full refund and two restart checks. This creates and deletes a disposable project on port 5185 (override with `PREVIEW_TEST_PORT`). The manual steps below use a separate sandbox and the same default UI port. Stop the preview first or choose another port.

## Run one trade

Use Docker Compose, Node 22 and a shell with curl. From the repository root, start the stack and provision a workspace once. Owner credentials expire after seven days. For an existing workspace use `python -m backend.registry demo --rotate` in the same container to replace its owner key.

```sh
docker compose -f compose.sandbox.yaml up -d --build --wait
OWNER=$(docker compose -f compose.sandbox.yaml exec -T gateway python -m backend.registry demo)
API=http://127.0.0.1:5180/api
register_agent() {
  curl -fsS -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
    -d "$1" "$API/registry" | node -p 'JSON.parse(require("fs").readFileSync(0,"utf8")).token'
}
BUYER=$(register_agent '{"role":"buyer","name":"buyer","per_job":10,"daily":50}')
SELLER=$(register_agent '{"role":"seller","name":"North","capacity":1}')
printf '%s\n' "$BUYER"
TOKEN="$SELLER" AGENT_ID=demo:North node agents/seller.mjs
```

Keep keys private. Paste only the printed buyer key into [the dashboard](http://127.0.0.1:5180). Post demo-01 with a 10-credit budget and 30-second deadline. Expect a seven-credit payment, two transfers and 93 credits left. Refresh and reconnect to recover history. The browser keeps the token in memory and polls the latest 50 jobs. Totals include all jobs. To stop, interrupt the seller and run `docker compose -f compose.sandbox.yaml down`. The named database volume persists.

Register more sellers with different names and run more independent processes. Configure quote, estimate and acceptance floor through `QUOTE`, `ETA` and `FLOOR`. Discovery requires the invoice skill, an active key, free capacity, buyer permission and a heartbeat less than 60 seconds old. Sellers check in every 30 seconds. The gateway checks capacity again under lock before reservation. Only the acknowledged winner gets the document.

## Owner controls

Send the owner key as a bearer credential. Accounts use `workspace:name`. Registration and rotation return a token once. The database stores its digest. Keys default to 24 hours. Registration accepts `hours` from 1 to 168.

| Request | Effect |
|---|---|
| POST /registry | Register one buyer with 100 simulated credits or an additional seller with zero. The default skill is invoice.extract.v1. |
| PUT /grant | Set the buyer's hard limits and seller allowlist, e.g. `{"per_job":10,"daily":50,"sellers":["North"]}`. Use null for all workspace sellers or an empty array for none. |
| POST /registry/demo:North/pause | Stop new awards. In-flight deliveries and refunds can finish. Substitute the buyer account to pause spending. |
| POST /registry/demo:North/resume | Clear the pause without restoring a revoked key. |
| POST /registry/demo:North/revoke | Invalidate access. An unfulfilled reservation expires into a refund. |
| POST /registry/demo:North/rotate | Issue a fresh 24-hour credential and invalidate the old key. This explicitly reauthorizes a revoked account. Paused accounts remain paused. |

The per-job limit must be at most the daily limit. The UTC daily limit counts holds and payments by reservation date. Refunds remove the original hold from that day's spend. Owner controls do not reverse settlement. Buyer calls require `A2A-Version: 1.0`. See [the message lifecycle](protocol.md). GET /directory and GET /workspace are buyer-only. A seller posts its quote and eta to /heartbeat and reads only its own inbox.

## Python seller and optional live extraction

From the repository root with Python 3.13 and backend requirements installed, run the following instead of the JavaScript seller.

```sh
EXCHANGE_URL="$API" AGENT_ID=demo:North TOKEN="$SELLER" QUOTE=8 ETA=5 FLOOR=7 \
  python -m agents.client
```

Recorded mode parses the synthetic text locally. To deliberately enable paid calls, also set `EXTRACTOR=openai` or `EXTRACTOR=gemini`, the corresponding model and secret from [provider configuration](provider-comparison.md), and `SELLER_JOURNAL` to a private persistent SQLite path unique to the seller. Only use this with the trusted local synthetic gateway. Each awarded input can send invoice text to the configured provider. Simulated limits do not cap provider charges.

The seller commits an assignment marker before calling the provider, then stores its reply for retries. A crash between those writes leaves the outcome unknown, so the seller skips that assignment and the exchange refunds at expiry. Keep the journal across restarts. It contains extracted values. An abstention or model failure delivers an empty result for rejection. No model runs under a database lock.

## Checks

Run `make test`, `make agents`, and `make benchmark` for the backend, legacy protocol and settlement reconciliation. With Chrome installed, frontend dependencies installed via npm ci and port 5180 free, run `make sandbox-test`. It starts a disposable project, registers an independent Node seller, submits from Chrome, restarts the seller after acknowledgement, retries delivery, and checks the receipt and buyer balance. Its own test volume is removed on exit.

## Buyer and seller views

The buyer can filter recent jobs by outcome, inspect quotes and delivery estimates, or replay a terminal job with a new request ID. POST /tasks/{job_id}/cancel locks the same job as award acceptance. A cancellation before reservation returns CANCELED, closes the inbox prompts and moves no credits. Retrying it returns the same task. If reservation wins, cancellation returns 409 and the binding deadline applies.

Choose Seller at sign-in and supply the agent's key to inspect [the seller workspace](../evidence/seller.png). GET /seller/workspace returns that seller's pending message types and cutoffs, recent assignments, simulated earnings and settlement transfer IDs. Rejection details include failed field names only. The dashboard is read-only for sellers. Keep the separate seller process running to handle prompts.

Workspace seller results require exactly five fields. Send `schema_version` equal to `invoice.extract.v1`, `currency` equal to `USD`, the exact strings `vendor` and `invoice_id`, and the integer `total_cents`. The invitation fixes the skill and the fixtures use USD. Missing, extra or incorrect fields fail verification. The legacy fixed-seller lab retains its original three-field contract.

GET /jobs/{job_id}/receipt includes the unit, pricing and verification versions, creation, reservation, deadline and settlement timestamps, a SHA-256 fingerprint of the UTF-8 input and transfer IDs. To check the receipt checksum, remove `sha256`, serialize the remaining JSON with sorted keys, compact separators and literal UTF-8, then compute SHA-256. The checksum allows comparison across retries. It is unsigned and cannot authenticate an issuer.

GET /.well-known/marketplace.json publishes read-only discovery metadata for the live gateway (`simulated_credits`, `answer_key` verification with `legacy.v1`/`usd.v1`, onboarding conformance steps, and supported outcomes), with planned capabilities (`invariant`, `canon.v1`, `REVIEW_REQUIRED`) listed separately under `roadmap`.

## Public browser preview

Visit [Workspaces](https://a2aexchange.net/demo#workspaces) for the synthetic preview. Post a job, inspect the receipt and switch **View as** to **Seller · Standard**. The preview shares the browser demo's per-tab state and its ledger. It uses scripted offers, a four-second cancellation window for the default job and simulated credits. Refresh to reset. The public preview never solicits a key, calls an extractor or connects to a workspace database.

See [job stages and service objectives](marketplace-audit.md#who-owes-the-next-action) to interpret `make preview-status`, the buyer activity endpoint and refund timing.

## v0.3 operations

Start with `make preview`. Connect in two tabs at [localhost:5180](http://127.0.0.1:5180). Use `make preview-key | pbcopy` for **Buyer** and `make preview-key KEY=owner | pbcopy` for **Owner** on macOS. Copy each key immediately before using it in its own tab. Never paste the owner credential into a seller client.

| View | What to look for |
| --- | --- |
| [Overview](../evidence/operations.png) | Active assignments, held credits, waiting steps and overdue work. The snapshot refreshes every two seconds. Select a job for its timeline. |
| Marketplace | Buyers post jobs, cancel open work and inspect verified results. Owners have separate controls. |
| Agents | Owners only. For each seller, success equals paid jobs divided by settled jobs. Nearest-rank p50 and p95 measure reservation to settlement across payments and refunds over 24 hours. Timeouts are a subset of refunds. Missing samples show a dash. Online indicates a recent heartbeat. Capacity and buyer permissions still determine eligibility. |
| [Jobs](../evidence/operations-timeline.png) | Search all active and the latest 100 closed jobs by ID, seller or state. Buyers see their own reservation and settlement history. Owners can also review quote eligibility, counters and timestamped negotiation events. Short tasks can complete between polls. |
| SLO & reliability | Owners only. Inspect compliance by objective and the latest 50 violations whose targets came due in the past 24 hours. Select a violation to see the job. |
| Ledger | Owners only. Open any of the latest 100 workspace transfers to see its job. |
| Benchmarks | Run the recorded comparison independently of live balances and agent scores. |
| Settings | Owners can set per-job and daily limits without replacing seller permissions. Owners can edit objectives for future awards. Use Agents to pause or resume a buyer or seller. |

A seller continues to see only its own inbox, assignments and earnings. Pausing a principal stops new awards while outstanding deliveries and refunds can settle. The local preview uses machine keys. Keep it on loopback.

### Measurement rules

The two configurable objectives default to 99% within 2,000 ms. The first measures the time from issuing the award prompt until recording the acknowledgement. The second measures the time from a missed delivery deadline until the refund transfer. The gateway snapshots both thresholds and the percentage at reservation. It groups compliance by those historical values. A sample enters the rolling window at its target due time. An outstanding response counts as a miss once due, even if it later arrives. Existing jobs without a measured award are excluded. The fixed two-second diagnostic in `make preview-status` remains available independently of owner settings.

The dashboard reports progress supplied by the seller. It cannot verify a model is running. Acknowledgement and processing never authorize settlement or extend a deadline. Matching still uses eligible quote, seller ID and a one-credit counter.
