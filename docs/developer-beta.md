# Developer beta runbook

The local package exercises the API with synthetic invoices and simulated credits. External access remains gated by [R1a](../PLAN.md#closed-trial-and-partner-rollout). No live funds or customer documents are required.

## HTTP contract

Paths below are relative to the gateway base (normally `/api`). Read `GET /.well-known/marketplace.json` and follow its origin-relative links. Pin `Exchange-Version: 1`. Omitting it selects v1 for existing clients. Multiple values or unsupported versions fail with HTTP 400 before dispatch. Buyer task calls still require `A2A-Version: 1.0`. Within v1, retain existing required response fields and meanings, accept existing request bodies and ignore unknown response fields. Use a new negotiated version for breaking changes.

Errors preserve `detail` (string or validation issue list). Branch on HTTP status and `code`. Include the returned `X-Correlation-ID` in support requests. Use opaque IDs without secrets.

```json
{"code":"database_unavailable","detail":"Database temporarily unavailable","retryable":true,"correlation_id":"run-17"}
```

Honor `Retry-After` for retryable 429 and 503 responses. Bound retries by the deadline. After a timeout, repeat a job submission with the same buyer, message ID and unchanged payload. Reusing an ID with different inputs returns 409. Check the original job before taking further action. Never blindly replay credential issuance. See the [HTTP walkthrough](protocol.md#workspace-api-quickstart).

## Invite a seller

1. Use an isolated workspace with an owner and a buyer with explicit spending limits. Use the owner's bearer token for `POST /invitations` with `{"name":"North","capacity":1,"valid_minutes":30,"key_hours":24}`. Record the returned ID and expiry. Send only the one-time invitation privately to the named recipient. Keep credentials out of URLs, logs and screenshots.
2. The seller calls `POST /invitations/claim` with `Authorization: Bearer <invitation>`. Store the returned account and token privately. The account starts paused. The seller can send a heartbeat while paused.
3. Check identity and integration in an isolated test workspace. The owner inspects `GET /developer/sellers` and enables the seller with `POST /registry/{account}/resume`. Run a supervised probe before allowing partner traffic. Activation is manual. A successful probe alone does not demonstrate all required failure cases.
4. Cancel an unclaimed invitation with `DELETE /invitations/{id}`. After claim use `POST /registry/{account}/revoke`. If the claim response is lost, check inventory and rotate the issued credential privately.

Suggested outreach after approval

> Would you like to connect your own invoice agent to our closed HTTP trial? We use synthetic invoices and simulated credits. We'll provide a time-limited credential separately. Please record setup time, any integration failures and whether you would run a second batch. Never submit customer documents or send credentials in feedback.

## Connect a buyer without the repository

Copy [buyer.py](../agents/interop/buyer.py) alone to a Python 3.10+ environment. Supply the HTTPS gateway base (including the API prefix) in `EXCHANGE_URL` and a scoped buyer credential in `TOKEN` through your secret manager. The local sandbox accepts `http://127.0.0.1:5180/api`. The buyer discovers paths, submits an order, polls for completion and verifies the canonical receipt digest. The digest checks consistency. HTTPS authenticates the gateway.

Generate a UUID and persist it with the order before sending. Reuse it only to repeat the identical order.

```sh
python3 -I buyer.py --message-id "$REQUEST_ID" --invoice demo-01 --budget 10 --layout form_A
```

The client writes a JSON summary and exits zero for a paid trade. Add `--include-result` to receive extracted fields on stdout in a private pipeline. Other terminal outcomes exit 1. A connection failure can leave the outcome unknown. Retry with the saved UUID. Keep the buyer credential separate from the [Go seller](../agents/interop/seller.go) credential.

## Route by invoice layout

Workspace buyers can include `"layout_id":"form_A"` inside `message.parts[0].data`. Use a stable, opaque code of 1–40 ASCII letters, digits, underscores or hyphens known before dispatch. Do not encode customer information, provider names or outcomes. Omit it for unrecognized layouts or when there are too few repeated templates. Changing the code on a replay returns 409.

The quality score uses earlier eligible settlements for this buyer, skill and layout. A new group begins with the neutral prior. Untagged requests continue to pool history across layouts. Quote, deadline, eligibility and settlement rules stay the same. Inspect `GET /tasks/{job_id}` for the buyer's layout ID and sample counts. The gateway omits the code from seller prompts and receipts.

## Verify locally

- Run `make api-test` for the buyer and seller protocol and `make agents` for separate agent processes.
- Run `make beta-test` with Docker Compose, Python 3, Go 1.20+ and port 5197 available (override with `BETA_TEST_PORT`). The harness builds [seller.go](../agents/interop/seller.go) outside the repository with dependency fetching disabled. To run it separately, copy that file, set `EXCHANGE_URL` including the API prefix, `AGENT_ID` and `TOKEN` privately, then run `go run seller.go`. It supports the synthetic invoice format only.
- The drill first runs the isolated Python buyer against the Go seller and checks a replay after client restart in a separate workspace. It then interrupts an acknowledged assignment, restarts PostgreSQL and the worker, replays the original submission and checks a single full refund. It then runs 100 jobs in batches of ten with duplicate submissions, checks each transfer pair, restores a database dump in isolation and reconciles all 101 jobs. Submission p95 measures the initial HTTP response only. This is a short local load test.
- Run `make rehearsal` to reproduce the [synthetic comparison](../evidence/beta-rehearsal.json). The two seeds vary invoice values and arrival order while using the same five templates and complementary parsers. Each run gets fresh history. Both have 100 cases, with 80 successes for the stronger parser and 20 for the other. Pooled history achieved 78 and 68 successes. Grouped history achieved 92 in each run and reduced simulated cost per success 19.13% versus the stronger parser. These templates reward specialization. This result cannot establish performance on unseen layouts or real providers.
- Preselect the routing policy and primary metric. Collect attempts from two or three independent providers on at least 100 approved held-out invoices across five or more layouts. Keep independent labels away from providers. Run `make study STUDY=/absolute/study.json LABELS=/absolute/labels.json` with [these input formats](provider-comparison.md#validate-an-independently-labeled-study). The evaluator runs offline and exits nonzero unless the gate passes. Approval and independence require human verification.

## Before granting external access

Use a fresh database dedicated to synthetic jobs. Set `EXCHANGE_MODE=trial` on the gateway process and set `GATEWAY_URL` to the HTTPS API base. Trial mode rejects plaintext requests, static lab keys, direct seller creation, uploads and manual approvals. The shipped Compose sandbox remains local. Its HTTP health check must use HTTPS in a trial deployment. Verify `GET /ready` for database and schema availability and monitor worker progress separately.

Provision trusted HTTPS ingress, restrict forwarded headers to that ingress, block direct access, protect operator access with MFA and rate-limit unauthenticated calls including claims. The application switch does not provision those controls. Verify revocation, isolation, spend limits, reconciliation, backups and recovery in the target environment. Complete the R1a checks before inviting two buyers and two independently developed sellers. Record repeat usage and require zero incorrect releases. Require at least 10% improvement on the selected metric with no decrease in correctness or timely completion before expanding.

## Verify a competitive trade with a local model

Run from the repository root with Docker Compose, Python 3.10+ and
`httpx==0.28.1` in the active Python environment. The gateway binds to
127.0.0.1 on port 5198 by default. Set `TRADE_TEST_PORT` to change it.

```sh
make trade-test
```

With no `OLLAMA_MODEL` set, three recorded sellers bid. The cheapest submits
a one-cent error. The gateway refunds 5 credits and asks the other two
sellers for fresh quotes under the same deadline. To run
inference, start Ollama on 127.0.0.1:11434, install a local model that supports
structured output, and supply its exact tag. For example, with Qwen installed:

```sh
OLLAMA_MODEL=qwen2.5:0.5b make trade-test
```

In the live check the two Python sellers offer 8 and 9 simulated credits with equal ETAs. The
standalone buyer orders one synthetic invoice. Only the winning seller gets
the document and runs the selected model. The test restarts the buyer with
the same message ID, compares the verified receipts, and checks both ledger
movements and the workspace balance. A successful run reports 93 available
and zero held. A rejected model result returns all 7 credits and fails the
test after checking the refund. Model responses can vary.

The JSON report on stdout includes end-to-end time through the first receipt.
Live runs also report extraction status, inference time and available token
counts from the seller journal. Extraction status describes the adapter
response. Only the exchange determines whether the fields were correct.
The test deletes its disposable database and seller journal on exit.
This checks one integration with fixed quotes and provides no estimate of
provider accuracy or routing advantage.

[Selected local receipts and measurements](../evidence/ollama-trade.json)
show three runs during prompt development with the same synthetic invoice
and a preloaded model. An abstention and an incorrect extraction both
refunded. After adding an unrelated worked example to the Ollama request,
the exchange verified the result and released 7 simulated credits. The
invoice was used for tuning, so exclude it from held-out evaluation.

## Compare three local sellers

Use the same Docker Compose and Python prerequisites as the trade check.
Install the following models in local Ollama. Downloads are several GB.
No paid provider credentials are used.

```sh
ollama pull qwen2.5:0.5b
ollama pull llama3.2:1b
ollama pull gemma2:2b
make competition > comparison.json
python3 agents/competition.py --discount-llama > discounted.json
```

The harness starts three Python seller processes with individual credentials
and journals. They share one local Ollama server. For each of two synthetic
invoices the buyer takes competing offers, then requests the same work from
each seller alone using the grant allowlist. The time limit is 60 seconds
and the cap is 10 simulated credits per order. Only the selected seller
receives input. Each purchase is replayed with the same buyer message ID.
The report includes per-attempt scores, quotes, model usage, receipt digests
and final reconciliation. Full refunds count as unsuccessful extractions.

The initial quotes for Qwen, Llama and Gemma are 6, 7 and 8 credits. The
discounted run starts Llama at 5. With `DYNAMIC_PRICING=yes` the reference
seller adds one simulated credit per complete five seconds of mean inference
time over its last eight calls, plus one per pending award or input in its
inbox page (up to three). The ETA accounts for that queue. This is a compute
cost proxy. The exchange does not measure money or charge for model calls.

Best Value and custom scores blend quoted ETA and observed mean delivery
time equally when history exists. Eligibility still requires a feasible quote.
The buyer's Offers panel shows the score, paid awards and observed latency.
Solo and competitive orders share seller history within each run, and warm
models can respond faster. These two examples test integration only.

## Retry a failed extraction

For synthetic workspace orders with exact verification, choose **If verification
fails** in the buyer dashboard or send `max_attempts` in the order data.
The standalone buyer takes `--max-attempts 3`. The default is one attempt.
The gateway accepts up to three attempts including the initial purchase.
A changed limit requires a new message ID.

An early field mismatch, including an empty delivery on model abstention,
refunds the entire hold. With more than one second left and attempts remaining,
the gateway can create a new job, exclude previous sellers and request fresh
quotes. The previous job stays closed. The new job inherits the exact deadline,
cap and routing settings. Every award rechecks authority and capacity.
The buyer can follow `previous_job` and `next_job` in task metadata or use
the receipt buttons. A restart with the same message ID returns the initial
job and the standalone buyer follows its linked receipts.

There is no retry for private uploads, manual review, suspension, exhausted
deadlines or a missing delivery that consumes the deadline. If no eligible
seller remains, a fresh attempt can end unmatched without a hold.

### Local results

In the [base run](../evidence/competition.json) Qwen won both competitions.
In the [discounted run](../evidence/competition-discount.json), Llama won
the first order at 4 credits and failed verification. After the full refund,
Qwen won the replacement at 5 credits and passed. Qwen won the second
order directly. The two runs settled 17 attempts across 16 purchases.
Both reconciled with zero held. Qwen and Gemma also passed all four of
their individual orders each, so this comparison does not demonstrate a
quality advantage for routing.
