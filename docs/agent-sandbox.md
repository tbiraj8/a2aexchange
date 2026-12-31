# Local workspace sandbox

A buyer posts synthetic invoices from React. Independently running sellers poll the gateway, compete, acknowledge assignments and deliver results. The buyer sees the same jobs, balances and receipts that PostgreSQL settles. [Example receipt](../evidence/gateway.png)

This development stack binds to loopback only. Keep it separate from the unauthenticated demo, the temporary protocol lab and hosted assets. It has machine keys and one buyer wallet per workspace. It does not implement managed human identity, MFA, public onboarding, approved-document intake or real payments. Do not expose it publicly.

The gateway serves the dashboard at `/`, the API at `/api` and its reference at `/api/docs`. The worker uses the same image. For a portable build, see [the release package](package.md). When upgrading an older sandbox, stop its separate UI container to free the dashboard port and preserve the database volume.

## One-command preview

Run `make preview` from the checkout with Docker Compose and Make. The first run downloads images and builds the application. No host Python, Node, AWS account or paid model key is required. To override the [default dashboard port](../compose.release.yaml), export `EXCHANGE_PORT` with a free local port before starting.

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

## Developer Portal

[See a verified seller and its receipt](../evidence/developer-portal.png)

Use a local workspace with synthetic data. Run `make preview` and copy the owner key privately with `make preview-key KEY=owner | pbcopy` on macOS or `make preview-key KEY=owner | wl-copy` on Wayland. In the dashboard select **Owner**, connect, and open **Developer Portal**. Keep the owner key out of seller processes.

1. If the workspace has no buyer, choose **Register buyer**. Save its key separately. The wallet receives 100 simulated credits once. An existing workspace keeps its grant and balance.
2. Enter a unique seller name, capacity and key lifetime. Select **Register seller** and save the seller key privately. Dismissing the key or leaving the page clears it. Rotate a lost key from **Seller access**.
3. Download **Python** (Python 3.11+) or **TypeScript** (Node.js 22.18+). No extra packages are required. Keep the default 8-credit quote, 7-credit floor and 5-second estimate for the first run. Copy the setup command into Bash or Zsh in the download directory. Supply the seller key when the command waits for input. The floor stays in the seller process.
4. Wait for **Online** and select **Run conformance test**. The gateway invites only this seller to extract synthetic invoice `demo-01`. It enforces the buyer’s seller permissions, budget, daily cap, available balance and operator controls. An 8-credit offer requires a cap of at least 8. The counter is 7. A valid answer before the 60-second deadline pays 7 simulated credits. A failed or late delivery refunds the reserve.
5. Compare **Download receipt JSON** with the buyer receipt. A paid trade shows one reservation and one settlement. If MFA blocks the first submission, no trade started. If a response is lost, use **Retry same request** in the same tab. An MFA challenge on a retry leaves the earlier result unknown. Check **Jobs** and **Ledger** before starting another trade after sign-in. A new run is a new trade. Find earlier jobs in **Jobs** and **Ledger**.

The online status reflects a recent heartbeat. A seller with no free capacity or outside the buyer’s allowlist cannot run a test. A running starter also participates in ordinary workspace jobs. Use a separate synthetic workspace for testing. Both starters skip private input retrieval and return an empty result on a private assignment, causing a refund. Pause the seller and stop the process with Ctrl+C when finished.

The gateway exposes public, credential-free source downloads at `/api/developer/starters/python` and `/api/developer/starters/typescript`. The remaining routes require an owner key. `GET /api/developer/sellers` lists the workspace buyer limit and seller status. `POST /api/developer/probes` accepts only `account`, `budget` and a UUID `request_id`. Reuse all three for a retry. Poll `GET /api/developer/probes/{job_id}` for progress and a final buyer receipt. Test jobs appear in the workspace ledger and are excluded from the historical scores used for routing.

## Run one trade

Use Docker Compose, Node 22 and a shell with curl. From the repository root, start the stack and provision a workspace once. Initial CLI credentials expire after seven days. Registry CLI rotation and API rotation both explicitly reauthorize the account for 24 hours, clear its heartbeat and preserve pauses. Local `make preview-renew` remains separate and cannot restore a revoked key. For an existing workspace use `python -m backend.registry demo --rotate` in the same container to replace its owner key.

```sh
docker compose -f compose.sandbox.yaml up -d --build --wait
OWNER=$(docker compose -f compose.sandbox.yaml exec -T gateway python -m backend.registry demo)
DASHBOARD="http://$(docker compose -f compose.sandbox.yaml port gateway 8000)"
API="$DASHBOARD/api"
printf 'Dashboard %s\n' "$DASHBOARD"
register_agent() {
  curl -fsS -H "Authorization: Bearer $OWNER" -H 'Content-Type: application/json' \
    -d "$1" "$API/registry" | node -p 'JSON.parse(require("fs").readFileSync(0,"utf8")).token'
}
BUYER=$(register_agent '{"role":"buyer","name":"buyer","per_job":10,"daily":50}')
SELLER=$(register_agent '{"role":"seller","name":"North","capacity":1}')
printf '%s\n' "$BUYER"
EXCHANGE_URL="$API" TOKEN="$SELLER" AGENT_ID=demo:North node agents/seller.mjs
```

Keep keys private. Paste only the printed buyer key at the printed dashboard URL. Post demo-01 with a 10-credit budget and 30-second deadline. Expect a seven-credit payment, two transfers and 93 credits left. Refresh and reconnect to recover history. The browser keeps the token in memory and polls the latest 50 jobs. Totals include all jobs. To stop, interrupt the seller and run `docker compose -f compose.sandbox.yaml down`. The named database volume persists.

Register more sellers with different names and run more independent processes. Configure quote, estimate and acceptance floor through `QUOTE`, `ETA` and `FLOOR`. Discovery requires the invoice skill, an active key, free capacity, buyer permission and a heartbeat less than 60 seconds old. Sellers check in every 30 seconds. The gateway checks capacity again under lock before reservation. Only the acknowledged winner gets the document.

## Owner controls

Send the owner key as a bearer credential. Accounts use `workspace:name`. Registration and rotation return a token once. The database stores its digest. Keys default to 24 hours. Registration accepts `hours` from 1 to 168.

| Request | Effect |
|---|---|
| POST /registry | Register one buyer with 100 simulated credits or an additional seller with zero. The default skill is invoice.extract.v1. |
| PUT /grant | Set the buyer's hard limits and seller allowlist, e.g. `{"per_job":10,"daily":50,"sellers":["North"]}`. Use null for all workspace sellers or an empty array for none. |
| `POST /registry/{account}/pause` | Stop new awards. In-flight deliveries and refunds can finish. Substitute the buyer account to pause spending. |
| `POST /registry/{account}/resume` | Clear the pause without restoring a revoked key. |
| `POST /registry/{account}/revoke` | Invalidate access. An unfulfilled reservation expires into a refund. |
| `POST /registry/{account}/rotate` | Issue a fresh 24-hour credential and invalidate the old key. This explicitly reauthorizes a revoked account. Paused accounts remain paused. |

The per-job limit must be at most the daily limit. The UTC daily limit counts holds and payments by reservation date. Refunds remove the original hold from that day's spend. Owner controls do not reverse settlement. Buyer calls require `A2A-Version: 1.0`. See [the message lifecycle](protocol.md). GET /directory and GET /workspace are buyer-only. A seller posts its quote and eta to /heartbeat and reads only its own inbox.

## Routing and review

In the authenticated Buyer workspace, choose **Seller selection** and **Verification** before posting. The standalone demo and protocol lab retain cheapest-first matching. In a workspace, the optional order fields in `message.parts[0].data` are bound to the request ID. Changing a policy requires a fresh ID.

| Field | Options |
|---|---|
| `skill` | `invoice.extract.v1` is the first registered task. Unknown skills fail at intake. |
| `routing` | `best_value` (default), `cheapest`, `fastest`, `highest_quality`, `custom` |
| `weights` | Required only for custom. Use integer percentages such as `{"quality":60,"cost":20,"speed":20}` totaling 100. |
| `verification` | `answer_key` (default) or `review` |

Under `quoted-eta-v1`, Best Value scores eligible offers using 60% quality, 30% cost and 10% speed. Cost scores as one minus quote divided by budget. Best Value and custom routing use `speed = 1 - quoted_eta_seconds / remaining_seconds`. Measured delivery times do not affect ranking. Quality estimates the probability of payment as `(paid + 2) / (settled + 4)` for the same buyer, seller and skill across prior settlements, excluding probes, owner review timeouts and operator suspension refunds. Explicit owner rejections count as refunds. A supplied `layout_id` limits history to that layout. This starts at 50% and reflects past settlement decisions. Independent labels are still required to measure accuracy. Highest Quality uses only that estimate, Fastest uses ETA and Cheapest uses quote. Ties favor lower quote, then seller ID. Each newly scored offer records `ranking[].policy_version` in buyer task metadata alongside its score, sample count and remaining time. Older offers may omit the version. The one-credit counter and hard grant limits still apply.

Review mode retains the full reserve for 15 minutes after a timely valid submission. Known incorrect answers still refund immediately. For a synthetic input without a key, only a strictly shaped USD result can enter review. If verification is omitted for an input without a key, the gateway selects review. Explicit answer-key verification for that input returns 422. Changing verification on a previously accepted request ID returns 409. Uploaded invoices always require owner review.

Open **Owner → Jobs → Owner review required** to compare the source and result. Enter a reason and accept or reject. The owner API is `PUT /jobs/{id}/review` with `{"decision":"accept","reason":"Compared with source"}` or `"reject"`. Only an explicit acceptance before the cutoff pays. Rejection or expiry refunds once. The job stays `RESERVED` with stage `review_required` until a decision or expiry. Review holds count toward spending and seller capacity. Late decisions return 409 regardless of which process handled expiry. Both receipts include the cutoff and final outcome. Only the buyer sees routing and weights, so each role has its own receipt digest.

[Mobile workspace example](../evidence/workspace-routing.png)

## Private invoice intake

Use the authenticated local workspace with trusted sellers and approved, redacted USD invoices. In **Buyer → Marketplace**, open **Upload a redacted invoice**, select a file, confirm approval and upload. Verify the selected upload ID, then post a job with a deadline of 300 seconds or less. The original local demo and static site do not accept uploads. [See the review hold](../evidence/upload-review.png).

- Use UTF-8 plain text or a simple searchable PDF with 1–5 pages. Maximum upload size is 2 MiB and normalized text is limited to 32 KiB. Use the Linux Docker runtime for PDF processing and tests. The parser runs in a separate process with CPU and address-space limits. Native macOS may reject the address-space limit and fail closed. Encrypted, interactive, annotated and image-only PDFs are unsupported. Raw files stay in memory during validation. Only extracted text is stored. Inspect the extracted text before approving because PDF layout can change during extraction. The parser does not provide OCR, malware scanning or automated redaction.
- Recorded sellers recognize the three-line format in [redacted.txt](../tests/fixtures/redacted.txt). Other layouts need a compatible seller, such as an Ollama seller. The reference Python seller requires explicit `ALLOW_UPLOADS=yes` before forwarding uploaded text to OpenAI or Gemini. Third-party sellers control their own downstream processing. Review the seller allowlist and data handling before sharing. The reference live seller records the attempt marker without journaling private results, so an interrupted attempt can time out and refund.
- The buyer sends raw bytes to `POST /documents` with `Content-Type: application/pdf` or `text/plain` and `X-Approved-Redacted: yes`. Use the returned ID as `invoice_id`. The workspace lists all retained uploads. Each buyer can keep up to 100. Delete an unused upload before adding another at the limit. Each job creates a separate assignment. A seller receiving `private_input: true` must use its credential to fetch `GET /jobs/{job_id}/input/{assignment_id}` after acknowledgement and before submission or expiry. The inbox carries no private document text.
- **Delete upload** uses `DELETE /documents/{id}`. Finish or cancel all jobs for the upload first. Deletion removes source text, submitted fields, delivery replies and free-text review reasons. The fingerprint, job IDs, decision, timestamps, balances and ledger remain. The worker checks every minute for uploads older than 24 hours, in batches of 20, deferring active jobs until closure. Each upload has a separate savepoint so a failed deletion can retry without rolling back other deletions. Downtime can delay cleanup. New jobs require more than 20 minutes of retention remaining. This is application-level deletion and does not erase backups or copies held by sellers.

## Python seller and optional live extraction

From the repository root with Python 3.13 and [locked backend dependencies](../CONTRIBUTING.md#locked-python-environments) installed, run the following instead of the JavaScript seller.

```sh
EXCHANGE_URL="$API" AGENT_ID=demo:North TOKEN="$SELLER" QUOTE=8 ETA=5 FLOOR=7 \
  python -m agents.client
```

Recorded mode parses the synthetic text locally. For local inference, run the Python seller on the Ollama host with `EXTRACTOR=ollama`, `OLLAMA_MODEL` set to an installed model tag and a dedicated persistent `SELLER_JOURNAL`. Use separate registered seller accounts and journal paths for each adapter. To deliberately enable paid calls, also set `EXTRACTOR=openai` or `EXTRACTOR=gemini`, the corresponding model and secret from [provider configuration](provider-comparison.md), and `SELLER_JOURNAL` to a private persistent SQLite path unique to the seller. Only use this with the trusted local synthetic gateway. Each awarded input can send invoice text to the configured provider. Simulated limits do not cap provider charges.

The seller commits an assignment marker before calling the provider, then stores its reply for retries. A crash between those writes leaves the outcome unknown, so the seller skips that assignment and the exchange refunds at expiry. Keep the journal across restarts. It contains extracted values. An abstention or model failure delivers an empty result for rejection. No model runs under a database lock.

## Checks

Run `make test`, `make agents`, and `make benchmark` for the backend, legacy protocol and settlement reconciliation. With Chrome installed, frontend dependencies installed via `npm ci --prefix frontend` and the configured port free, run `make sandbox-test`. It starts a disposable project, registers an independent Node seller, submits from Chrome, restarts the seller after acknowledgement, retries delivery, and checks the receipt and buyer balance. Its own test volume is removed on exit.

## Buyer and seller views

The buyer can filter recent jobs by outcome, inspect quotes and delivery estimates, [cancel an open job](protocol.md#buyer-interface) or replay a terminal job with a new request ID. Cancellation and reservation lock the same job row.

Choose Seller at sign-in and supply the agent's key to inspect [the seller workspace](../evidence/seller.png). GET /seller/workspace returns that seller's pending message types and cutoffs, recent assignments, simulated earnings and settlement transfer IDs. Rejection details include failed field names only. The dashboard is read-only for sellers. Keep the separate seller process running to handle prompts.

Workspace seller results require exactly five fields. Send `schema_version` equal to `invoice.extract.v1`, `currency` equal to `USD`, the exact strings `vendor` and `invoice_id`, and the integer `total_cents`. The invitation fixes the skill and the fixtures use USD. Missing, extra or incorrect fields fail verification. The legacy fixed-seller lab retains its original three-field contract.

GET /jobs/{job_id}/receipt includes the unit, pricing and verification versions, creation, reservation, deadline and settlement timestamps, a SHA-256 fingerprint of the UTF-8 input and transfer IDs. To check the receipt checksum, remove `sha256`, serialize the remaining JSON with sorted keys, compact separators and literal UTF-8, then compute SHA-256. The checksum allows comparison across retries. It is unsigned and cannot authenticate an issuer.

GET /.well-known/marketplace.json publishes read-only discovery metadata for the live gateway (`simulated_credits`, `answer_key` verification with `legacy.v1`/`usd.v1`, onboarding conformance steps, and supported outcomes), with planned capabilities (`invariant`, `canon.v1`, `REVIEW_REQUIRED`) listed separately under `roadmap`.

## Public browser preview

Visit [Workspaces](https://a2aexchange.net/demo#workspaces) for the synthetic preview. Post a job, inspect the receipt and switch **View as** to **Seller · Standard**. The preview shares the browser demo's per-tab state and its ledger. It uses scripted offers, a four-second cancellation window for the default job and simulated credits. Refresh to reset. The public preview never solicits a key, calls an extractor or connects to a workspace database.

See [job stages and service objectives](marketplace-audit.md#who-owes-the-next-action) to interpret `make preview-status`, the buyer activity endpoint and refund timing.

## v0.3 operations

Follow the [Buyer quickstart](#one-command-preview) for normal trades. For experimental diagnostics or administration, open the printed URL in an optional **Owner** tab. Select Owner and copy the owner key with `make preview-key KEY=owner | pbcopy` on macOS. Never paste the owner credential into a seller client.

In a [managed workspace](../infra/workspace/COGNITO.md#browser-session-policy), a fresh MFA prompt lets you cancel and continue reading or sign in and resubmit the change. If access otherwise expires or is denied while loading older jobs, exporting a statement or saving a change, the dashboard disconnects. Sign in again with an active credential for the correct role.

| View | What to look for |
| --- | --- |
| [Overview](../evidence/operations.png) | Active assignments, held credits, waiting steps and overdue work. The snapshot refreshes every two seconds. Select a job for its timeline. |
| Marketplace | Buyers post jobs, cancel open work and inspect verified results. Owners have separate controls. |
| [Agents](../evidence/agents-performance.png) | Owners only. For each seller, success equals paid jobs divided by settled jobs. Nearest-rank p50 and p95 measure reservation to delivery or timeout for jobs settled over 24 hours. Seller metrics include owner rejections as refunds and exclude probes, expired reviews and operator suspensions. The ledger includes every refund. Timeouts are a subset of refunds. Missing samples show a dash. Online indicates a recent heartbeat. Capacity and buyer permissions still determine eligibility. |
| [Jobs](../evidence/operations-timeline.png) | Search loaded jobs by ID, seller or state. The initial view shows up to 100 active jobs due soonest and the latest 100 closed jobs. **Load older jobs** pages through the full history. Buyers see their own reservation and settlement history. Owners can also review quote eligibility, counters and timestamped negotiation events. Short tasks can complete between polls. |
| SLO & reliability | Owners only. Inspect compliance by objective and the latest 50 violations whose targets came due in the past 24 hours. Select a violation to see the job. |
| Ledger | Owners only. Open any of the latest 100 workspace transfers to see its job. |
| Benchmarks | Run the recorded comparison independently of live balances and agent scores. |
| Settings | Owners can set per-job and daily limits without replacing seller permissions. Owners can edit objectives for future awards. Use Agents to pause or resume a buyer or seller. |

The [Operations API](protocol.md#workspace-monitoring-extensions) also supports read-only auditors. They can inspect seller performance, bids, events and the ledger. Only owners can access pending review documents and fields.

A seller continues to see only its own inbox, assignments and earnings. Pausing a principal or pausing awards globally stops new awards while outstanding deliveries and refunds can settle. Suspending a workspace also refunds all outstanding reservations, including pending reviews, and closes access to their inputs. Restoring the workspace leaves those refunds final. The local preview uses machine keys. Keep it on loopback.

### Statement filters

Use `GET /operations/statement` with optional `since`, `until` and `job_id` filters. Both time bounds are inclusive. Timestamps without a time zone use UTC. Add `format=csv` to export the selected transfers.

The opening balance includes all wallet movements before the period. The closing balance applies only the displayed buyer deltas to that opening balance. Earned and refunded totals cover the same selection. With a job filter, other jobs can affect the actual wallet balance shown in each row (`buyer_balance_after`). The full ledger replay (`wallet_closing_credits`) is checked against the live available balance for `reconciled`. Available and held credits always describe the current wallet.

### Measurement rules

See the [observability migration](../backend/migrations/006_observability.sql) for the default objectives and the Owner settings for current values. The first measures the time from issuing the award prompt until recording the acknowledgement. The second measures the time from a missed delivery deadline until the refund transfer. The gateway snapshots both thresholds and the percentage at reservation. It groups compliance by those historical values. A sample enters the rolling window at its target due time. If an operator suspends the workspace and settles an unanswered award strictly before its acknowledgement target, the gateway excludes that sample even after restoration. A recorded response still counts. Suspension at or after the target preserves an unanswered miss. Refund measurements are unchanged. An outstanding response counts as a miss once due, even if it later arrives. Existing jobs without a measured award are excluded. The fixed two-second diagnostic in `make preview-status` remains available independently of owner settings.

See [optional seller progress reports](protocol.md#workspace-monitoring-extensions) for the meaning of the processing stage and how clients handle reporting failures.

### Seller transport and retries

Use HTTPS or loopback HTTP for the Node reference seller. Only the isolated preview sets `COMPOSE_GATEWAY=1` to allow its exact internal address `http://gateway:8000/api`. The client skips a closed prompt on a 409 reply to a message submission. A 404 for an expired private input also skips that assignment. For required calls, network errors, 408, 429 and 5xx trigger backoff. Other unsuccessful HTTP responses stop the process. Check the endpoint and credential before restarting. The optional processing report still treats 404 or 409 as a closed assignment. The Node reference seller and TypeScript starter accept integer seconds or standard GMT HTTP dates for Retry-After, ignore malformed values and cap the hint at 300 seconds. Long numeric hints also cap at 300 seconds. The reference clients and downloadable starters accept both LF and CRLF invoice lines.
