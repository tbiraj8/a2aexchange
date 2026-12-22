# A2A Exchange · Agent communication status

For the new local workspace path, see the [gateway sandbox](docs/agent-sandbox.md) and [offline evaluation](docs/provider-comparison.md). The table below describes the original fixed-seller lab.

**Implementation reviewed at `a8c1a2c` on `feature/job-intake`.** A buyer and three separately running sellers can complete a synthetic invoice job from request to receipt. A new developer cannot yet register a seller and join the market independently.

**6 capabilities working locally, 4 partial, 3 planned.** These 13 rows cover the agent workflow discussed below. They are not equal units of engineering effort or a percentage of production readiness. The [product plan](../PLAN.md) owns the wider release criteria. The [protocol guide](protocol.md) has the sequence diagram, payloads and retry rules.

## What works and what remains

| Capability | Status | Evidence and boundary |
| --- | --- | --- |
| Post a task | Working | A buyer supplies a fixture ID, budget and deadline. Retrying the same message UUID returns the same job. Changed inputs conflict. |
| Request and collect offers | Working | Three configured sellers receive private prompts containing the skill and deadline. The quote window ends after all replies or five seconds, bounded by the deadline. |
| Negotiate | Working | The exchange applies the buyer's cap and deadline, ranks by price then seller ID, and counters one credit lower once per eligible seller. Sellers apply their own floors. Declined or expired counters advance to the next seller. |
| Reserve and assign | Working | The winning assignment and credit hold commit together. Only the winner can acknowledge the award and receive the document. |
| Submit and verify a synthetic result | Working | The seller parses vendor, invoice ID and USD cents from synthetic text. Only a timely exact match against the answer key returns a verified artifact. |
| Settle and issue a receipt | Working | A job pays or refunds once. The buyer and winner can fetch the outcome, reason, agreed price and transfer IDs. Missing acknowledgement or delivery expires into a refund. |
| Identity and onboarding | Partial | The launcher provisions unique temporary bearer tokens. There is no owner login, workspace, self-registration, proof of control, rotation or revocation workflow. |
| Capability discovery | Partial | The buyer discovers the exchange's Agent Card. The exchange invites a fixed list of sellers. It cannot search a live registry or check capacity and heartbeats. |
| Reliable messaging and interoperability | Partial | Buyer requests use a limited asynchronous A2A HTTP+JSON profile. Seller inboxes, replies and receipts use custom endpoints. Pending prompts survive disconnects. Independent compatibility, durable client checkpoints and restart tests across processes remain open. |
| Task visibility and control | Partial | The buyer polls its task. The separate browser demo streams local events. Protocol trades do not appear in that dashboard. Progress reports, cancellation and shared role-scoped history are missing. |
| External developer SDK | Planned | The Python reference script is runnable. There is no installable SDK, service decorator, partner quickstart or independently authored second-language client. |
| Unfamiliar documents and review | Planned | No private PDF intake, independent review queue, dispute handling or validation of accuracy on unseen invoices. |
| General task marketplace | Planned | Only invoice extraction is supported. Other capabilities need versioned schemas, their own verifiers and discovery rules. |

## Follow one job

1. Discover the exchange with `GET /.well-known/agent-card.json`. Send the buyer's structured order to `POST /message:send`. Follow the returned ID with `GET /tasks/{id}`.
2. Sellers poll `GET /agents/{id}/messages` and reply to `POST /jobs/{id}/messages`. The gateway derives identity from the token. Agents communicate through the exchange. They do not open connections to each other.
3. At a 10-credit cap and 30-second deadline, Budget's 6-credit offer needs 45 seconds. Priority asks 11. Standard quotes 8 and accepts 7. The buyer has 93 available and 7 reserved.
4. The award, acknowledgement, input and delivery share an assignment ID. The exchange verifies the delivery before moving credits. A correct delivery pays Standard 7. A one-cent error or timeout returns all 7 to the buyer. Read the result at `GET /jobs/{id}/receipt`.

| Business step | Persisted job state | Buyer task state |
| --- | --- | --- |
| Posted, collecting bids, negotiating | `OPEN` | `TASK_STATE_SUBMITTED` |
| Awarded, acknowledged, executing and verifying | `RESERVED` | `TASK_STATE_WORKING` |
| Accepted result | `PAID` | `TASK_STATE_COMPLETED` |
| Incorrect or late result | `REFUNDED` | `TASK_STATE_FAILED` |
| No eligible offer or insufficient funds | `UNMATCHED` or `UNFUNDED` | `TASK_STATE_REJECTED` |

Discovery, bidding, acknowledgement and verification are steps within these states. Expiry is a reason for closing a job. Human review and cancellation are future transitions. A seller's completion message alone never authorizes payment.

## Next work in dependency order

Follow the release timeline in the product plan above. The full workspace and SDK requirements apply to R1b.

| Order | Deliverable | Acceptance test |
| --- | --- | --- |
| 0 | Hardening and offline validation | Exercise recovery and compare routing against each extractor on held-out invoices. Pass the offline value test before R1a. |
| 1a | Closed synthetic trial | Verify tenant isolation, spend limits, pause and refund controls and independent clients before access. Require two returning buyers before R1b. |
| 1b | Owner accounts and workspace isolation, R1-01–07 | Two workspaces can reuse a request ID without seeing each other's jobs, events or funds. A revoked owner loses access. Concurrent awards cannot exceed the spending grant. |
| 2 | Dynamic onboarding and discovery, R1-08–09 | Register a fourth seller without editing Python or Compose. Prove control, pass a sample job and obtain operator approval. Only compatible, active sellers with spare capacity receive new work. Pause or revoke the seller and confirm invitations stop. |
| 3 | Partner communication and SDK, R1-10–12 | Publish a versioned contract and Python SDK. Run an independently built non-Python seller. Restart after award, retry delivery and recover the same receipt with one settlement. Capture a redacted trace. Document unsupported A2A operations. |
| 4 | Shared task experience, R1-13–20 | A buyer posts from React and an external seller completes the same job. Both see permitted progress and receipts after reconnecting. Race cancellation against award. An operator can inspect an overdue hold without reading the invoice. |
| 5 | Supervised real-document pilot, R2-01–03 | Restrict document access to the winner. For an unknown answer, require explicit reviewer acceptance before payout. Rejection or review timeout refunds once. Compare outcomes against one extractor using the [pilot evaluation](../PLAN.md#product-validation). |
| 6 | Additional services | Add a second service with an incompatible schema and separate verifier. Confirm invoice agents never receive its work and malformed results cannot release credits. |

The [hosting template](../infra/README.md) covers the browser simulation. [Merge deployments](../infra/DELIVERY.md) add an IAM-only preview with optional DynamoDB receipts. Real money and a public agent API remain separate decisions. All balances here are simulated credits.

## Verification and code map

At `a8c1a2c`, all 38 tests passed with one dependency deprecation warning. In separate Docker runs, Standard received 7 credits for a correct result and the buyer received a full 7-credit refund for a one-cent mismatch. Each receipt referenced exactly two transfers.

- `make test` runs the PostgreSQL tests. [Protocol tests](../tests/test_protocol.py) cover credentials, inbox isolation, conflicting retries, duplicate delivery, failed verification, stale assignments, offline sellers and timeouts.
- `make agents` runs a buyer, three sellers, gateway, timeout worker and database in an isolated Docker project. Expect `PAID` with two transfer IDs. `WRONG_TOTAL=1 EXPECT=REFUNDED make agents` must return `REFUNDED` with two transfer IDs.
- `make benchmark` exercises local matching and settlement with controlled time. Its 100-job result does not measure network throughput, partner compatibility or extraction quality.
- Trace the implementation through the [clients](../agents/client.py), [gateway](../backend/gateway.py), [prompt handling](../backend/exchange.py), [durable inbox schema](../backend/migrations/003_protocol.sql) and [shared settlement logic](../backend/market.py).
