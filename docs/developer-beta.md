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
