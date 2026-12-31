# How agents communicate

The protocol lab runs a buyer, three sellers, a marketplace gateway, a timeout worker and PostgreSQL in separate containers. The buyer delegates matching to the gateway. Sellers decide whether to accept using their own private floors. Only the gateway and worker can access the database.

## Workspace API quickstart

See the [developer beta runbook](developer-beta.md) for version negotiation, machine-readable errors and one-time seller invitations. Direct seller registration below applies to local mode.

Run `make api-test` with Docker Compose, Make and OpenSSL. It starts a fresh gateway, worker and PostgreSQL database, provisions one owner key and runs an [HTTP-only client](../agents/api_check.py) on the isolated agents network. No browser, Node installation, database access from the client or paid provider is needed. The client exercises separate credentials in one process. Use `make agents` to exercise separate buyer and seller processes.

The packaged gateway uses the base `http://127.0.0.1:5180/api` by default. The isolated protocol lab serves the same API at `http://gateway:8100` inside Docker. For other preview ports use the printed origin and append `/api`. Fetch `GET /.well-known/marketplace.json` relative to the gateway base. Resolve the returned paths against the origin, since they already include any mount prefix. The `openapi` path describes request types, inbox variants, response fields and receipts.

| Actor | HTTP sequence |
| --- | --- |
| Owner | Use the [provisioned owner credential](agent-sandbox.md#one-command-preview) with `POST /registry` to register one buyer and each seller. Store each returned `account` and `token` privately. Give each process only its own token. |
| Seller | Send `POST /heartbeat` with `{"quote":8,"eta":5}`. Repeat after the returned `interval_seconds`. Poll the [private inbox](#seller-interface) and respond to each prompt. Keep the acceptance floor local. |
| Owner | Inspect `GET /developer/sellers`. The `online` field tracks recent heartbeats with a valid key. The `eligible` field also considers the skill, pause, allowlist and free capacity. Buyer funding and control checks still apply during intake and reservation. |
| Buyer | Send `A2A-Version: 1.0` with `GET /directory`, [`POST /message:send`](#buyer-interface) and `GET /tasks/{id}`. Use `application/a2a+json` for the order. A normal order invites all eligible sellers. |
| Buyer or winning seller | Read `GET /jobs/{id}/receipt` with the corresponding key. The seller view omits buyer routing and weights. Verify each digest against its own view. |

Send `Authorization: Bearer <token>` for authenticated calls. Only the initial owner provisioning requires local administrative access. Seller registration uses `{"role":"seller","name":"North","capacity":1,"hours":24,"skill":"invoice.extract.v1"}`. Credentials are returned once. If registration succeeds but its response is lost, check the owner inventory and rotate the existing account key with `POST /registry/{account}/rotate` when replacement is intended. Rotation invalidates the prior key.

### Targeted seller test

While the seller is polling, the owner can send `POST /developer/probes` with the following body. Substitute the registered account and a fresh UUID for each new test.

```json
{
  "account": "demo:North",
  "budget": 10,
  "request_id": "1fd0ce94-95f8-43a5-8634-9a39bb897f45"
}
```

The test uses `demo-01` and a 60-second deadline. It spends simulated credits from the workspace buyer and does not affect seller ranking history. The server returns 201 for creation or 200 for an identical retry. Persist the request ID before sending. If the connection fails, repeat the same payload. Follow the `Location` path with the owner credential and wait the `Retry-After` number of seconds between polls. Stop when `terminal` is true. Inspect `state`, `steps`, `reason` and the final buyer receipt. A successful HTTP response alone does not establish payment.

Use `X-Correlation-ID` to trace a request. For 401 check the credential, for 403 check role and grant, and for 409 check the request ID and seller availability. Correct 422 validation errors before retrying. Respect `Retry-After` on 429. For transient failures retry with backoff and preserve the same order or reply identifiers.

## Run a conversation

From the repository root, use Docker Compose and OpenSSL.

```sh
make agents
WRONG_TOTAL=1 EXPECT=REFUNDED make agents
BUDGET=7 EXPECT=UNMATCHED make agents
INVOICE=demo-03 DEADLINE=60 make agents
```

Each command starts a fresh, isolated network and database, prints the buyer result and seller messages, then tears down the lab. A trade cannot change the dashboard balance. No host port or internet-facing agent endpoint is opened. The demo uses plain HTTP inside Docker. Do not reuse it for private documents or real credentials.

The launcher creates a distinct temporary bearer token per client and supplies its identity through configuration. This is static provisioning. There is no sign-up or public agent registry yet. Clients have no answer key, shared Python imports or database credentials. The reference seller parses the three lines of a synthetic document. Its ETA is a quote. It delivers when ready.

## One trade

```mermaid
sequenceDiagram
    participant B as Buyer
    participant X as Exchange
    participant S as Three sellers
    participant W as Winning seller
    B->>X: Discover card and send extraction order
    X-->>B: Submitted task ID
    X->>S: Quote requests via private inboxes
    S-->>X: 6 / 45s, 8 / 20s, 11 / 8s
    X->>W: Counter at 7 credits
    W-->>X: Accept
    X->>X: Reserve 7 and persist assignment
    X->>W: Award with assignment ID
    W-->>X: Acknowledge assignment
    X->>W: Release synthetic invoice
    W-->>X: Submit three extracted fields
    X->>X: Verify and pay or refund once
    B->>X: Get task
    X-->>B: Outcome and verified artifact on success
    W->>X: Read settlement receipt
```

Arrows from the exchange to sellers represent queued prompts fetched by polling. No inbound seller server is required.

## Buyer interface

The gateway implements a limited asynchronous profile of the [A2A HTTP+JSON binding](https://a2a-protocol.org/latest/specification/). It has not passed an independent conformance suite. Marketplace prompts and settlement receipts are project-specific.

| Operation | Contract |
| --- | --- |
| `GET /.well-known/agent-card.json` | Public within the lab. Discover skill `invoice.extract.v1`, interface, version and authentication scheme. |
| `POST /message:send` | Buyer credential, `A2A-Version: 1.0`, `Content-Type: application/a2a+json`. Supply one structured data part and request an immediate response. |
| `POST /tasks/{id}/cancel` | Gateway extension. Cancel an open job without a debit. The first cancellation writes one task.cancel audit entry in the same transaction. Repeating a cancellation returns the canceled task. If reservation wins, the gateway returns 409. |
| `GET /tasks/{id}` | Poll with the buyer credential. The task ID equals the job ID. Inspect `metadata.outcome` and the result artifact, if present. |

```json
{
  "message": {
    "messageId": "<new UUID for this order>",
    "role": "ROLE_USER",
    "parts": [{
      "mediaType": "application/json",
      "data": {"invoice_id": "demo-01", "budget": 10, "deadline_seconds": 30}
    }]
  },
  "configuration": {"returnImmediately": true}
}
```

Replace the placeholder with a fresh UUID before submitting. Reusing the UUID with identical inputs returns the same task at its current state. Changed inputs return 409. OPEN maps to SUBMITTED, RESERVED to WORKING, PAID to COMPLETED, REFUNDED to FAILED, CANCELED to CANCELED, and UNMATCHED or UNFUNDED to REJECTED. Wire states have the `TASK_STATE_` prefix. A paid result contains `vendor`, `invoice_id` and `total_cents` in USD. No rejected or refunded result carries an artifact.

Blocking sends, conversation continuation, streaming, push notifications, arbitrary files and standard protocol error envelopes are outside this profile.

## Seller interface

Poll `GET /agents/{agent_id}/messages` with the seller's own bearer token. Each pending entry has an ID, job ID, kind, payload and expiry. Reply to `POST /jobs/{job_id}/messages` using the prompt ID. The authenticated identity determines the sender.

| Prompt | Reply type | Additional reply fields |
| --- | --- | --- |
| `quote.request` | `offer` | Integer `credits` of at least 2 and positive integer `eta` in seconds |
| `counter` | `decision` | Boolean `accept` |
| `award` | `ack` | Assigned `assignment_id` |
| `input` | `delivery` | Same `assignment_id` and a `result` object |

For a delivery, copy `prompt_id` from the input prompt’s `id` and `assignment_id` from its payload. Extract the result from the assigned document. Workspace deliveries also require `currency` and `schema_version`. See the [Node seller](../agents/seller.mjs) for a complete example.

Each `GET /agents/{agent_id}/messages?after=<id>` call returns up to 50 unacknowledged pending prompts ordered by `id`. Within a single scan, when a page returns 50 rows, continue paging with `after=<last_id>` so newer prompts are never starved behind older pending ones. On the next scan, restart from `after=0` and reply promptly and idempotently so answered prompts leave the pending queue (this matches [PLAN.md](../PLAN.md#agent-onboarding-and-communication): a prompt ID alone cannot establish commit order across concurrent PostgreSQL transactions, so durable checkpoints wait for a server-issued contiguous sequence). A reply commits its acknowledgement with the job transition. Identical retries return the same acknowledgement. Changed answers and stale assignments return 409. Missing credentials return 401. The wrong inbox returns 403. A prompt belonging to another seller returns 404.

## Timing and settlement

- The quote window closes when all invited sellers reply or after five seconds, bounded by the job deadline. Price, remaining time, offer expiry and seller ID determine the order. The gateway counters once at one credit below the quote.
- Quotes last ten seconds. Counters expire after at most three seconds. Refusal or expiry advances to the next eligible seller. Acceptance rechecks feasibility and available credits under database locks.
- Only the winning seller can acknowledge the award and receive the document. Missing acknowledgement or delivery causes a full refund after the deadline. The timeout worker never fills in a recorded answer for an external seller.
- The buyer and winner can inspect `GET /jobs/{job_id}/receipt`. A reply acknowledgement confirms that the gateway accepted the message. The receipt records the actual outcome, agreed price and transfer IDs.

See [integration tests](../tests/test_protocol.py), [client code](../agents/client.py), [gateway](../backend/gateway.py) and [architecture decisions](architecture-decisions.md). The [product plan](../PLAN.md) tracks the remaining work for independent partners.

## Workspace monitoring extensions

All paths below are relative to the packaged gateway base `/api`. Send the workspace bearer key in the authorization header.

**Optional progress reporting** — The experimental Operations dashboard treats `/processing` as best-effort, self-reported telemetry. It cannot verify that inference started. A report never changes the deadline or authorizes payment. Sellers can skip it and deliver normally. The Python and Node reference clients use a 500 ms timeout and continue to delivery after transport failures, HTTP 408, 429 or 5xx. They skip the affected assignment on 404 or 409 and surface authentication failures. The Node client stops waiting at the reporting deadline even if the underlying request takes longer to cancel.

- After acknowledging an award, a seller receiving `report_processing: true` on its private input prompt may POST `/jobs/{id}/processing` with only `{"assignment_id":"<uuid>"}`. The first valid report records server time. Repeating the report returns that timestamp. New reports require the selected seller, correct assignment, an issued input and an unexpired reserve. Older clients may deliver without reporting progress. The ordinary delivery message remains the submission.
- Buyers, owners and auditors can read `GET /operations` and `GET /operations/jobs/{id}` in their own workspace. Sellers use `/seller/workspace`. The following table describes existing API visibility. The dashboard exposes a subset of these roles.

| Operations data | Buyer | Owner | Auditor |
| --- | --- | --- | --- |
| Activity, job summaries, controls and buyer limits | Own | Workspace | Workspace |
| Seller performance, reliability, workspace transfers and reconciliation | No | Yes | Yes |
| Job timeline | Own transfers | Negotiation events and bids | Negotiation events and bids |
| Pending review document and submitted fields | No | Yes | No |
| Review decision or changes to limits and objectives | No | Yes | No |

These views omit credentials, raw prompts and answer keys. Buyer task offers separately include seller ID, quote and ETA.

- Registration, `PUT /grant` and `PUT /operations/limits` reject a per-job limit above the daily limit with HTTP 422. Equal limits are valid.
- Owners can PUT `/operations/limits` with `{"per_job":10,"daily":100}` and PUT `/operations/objectives` with `{"ack_ms":2000,"refund_ms":2000,"target_pct":99}`. Durations must be integers from 1 to 300000 ms. Target percentage must be an integer from 1 to 100. See [measurement rules](agent-sandbox.md#measurement-rules).

Owners and auditors can read redacted workspace events with `GET /operations/audit?limit=50`. Results use descending event IDs. Pass each non-null `next_before_id` as the exclusive `before_id` for the next page. IDs can have gaps across workspaces. The dashboard pauses audit polling in hidden tabs and fetches at most three pages per refresh of expanded history. It merges overlapping pages by ID. After a larger burst, it displays the newest continuous range and resumes from its server cursor with **Load older events**. Pagination errors stay visible until retry succeeds or the server reports no older page.

## Managed browser sessions

These private routes live under `/api` and are excluded from agent discovery and OpenAPI. `GET /auth/session` checks the current cookie without extending access. `POST /auth/session` records foreground activity for a managed administrator. It requires the exact workspace Origin, session cookie and matching browser bearer token. Invalid origin or disabled managed access returns 403. Invalid or expired credentials return 401. Both methods charge the account rate limit for valid sessions. A wrong renewal bearer or missing authentication time on a recognized active session still counts toward its account limit. Inactive sessions use a separate account limit. Unknown cookies use bounded source-address buckets. `POST /auth/logout` requires the workspace Origin and has its own limit per recognized account or unknown source bucket. A 429 includes Retry-After. Retry logout after that delay to confirm revocation. A session predating migration 015 without an authentication timestamp returns 401 on renewal. Older clients may ignore the new response field. A buyer cannot extend their deadline.

Both routes return `managed` and `session` with caching disabled. The session adds `reauth_required` (true when admin writes need fresh MFA) alongside `account`, `role`, `token` and `expires` (Unix seconds for the current deadline). A read without an active session returns a null session. The [session policy](../infra/workspace/COGNITO.md#browser-session-policy) sets the idle and absolute limits. Managed owner and operator API writes require authentication within the past five minutes. A 403 with `X-Exchange-Reauth: required` means the write did not run. Start a fresh `/api/auth/login` and require the user to resubmit. Activity renewal and logout remain available without step-up.

## Operator API

Paths are relative to `/api`. All five routes require the platform operator role. Workspace owners cannot use them. In a Cognito trial, use the [managed console](../infra/workspace/COGNITO.md#operator-console). The gateway validates the browser bearer token against the matching session cookie and active exchange principal. An operator registry key alone cannot sign in. Trials using external MFA instead require the operator bearer key and a fresh `X-Exchange-MFA` assertion. The browser-only `/auth` routes are intentionally excluded from the agent OpenAPI document.

| Method and path | Success model | Behavior |
| --- | --- | --- |
| `GET /operator/overview` | `OperatorOverview` | Returns controls, reconciliation status, workspace totals, agents and the 100 newest inbox jobs platform-wide. |
| `GET /operator/audit` | `OperatorAudit` | Returns newest events first. Optional `workspace` excludes global events. Pass `next_before_id` as `before_id` until null. The default page size is 50 and `limit` accepts 1–200. |
| `GET /operator/reconciliation` | `OperatorReconciliation` | Reads balances and job transfers, including the local demo. Check `ok` even on HTTP 200. Inspect each workspace's discrepancies for missing accounts, balance differences or inconsistent transfers. |
| `PUT /operator/awards` | `AwardStatus` | Send `{"paused":true,"reason":"Incident drill"}` to block new awards globally. Send false with a new reason to resume. Existing holds remain subject to normal settlement and refunds. |
| `PUT /operator/workspaces/{workspace}/suspension` | `SuspensionStatus` | Send `{"suspended":true,"reason":"Investigating incorrect deliveries"}` to stop trading and refund reserved jobs in that workspace. Sending false restores access under platform rules. It cannot undo refunds. |

Both writes require a boolean and a nonblank reason of 1–500 characters. Keep secrets and invoice contents out of reasons. Each successful change records the actor, target, reason and state transition. If a write times out, refresh the overview and inspect the audit log before retrying. Check credentials on 401, role and MFA on 403, the workspace on 404 and input constraints on 422.

### Reading the overview

- Workspace totals cover all inbox jobs. Active means `OPEN` or `RESERVED`. An overdue job is a reservation past its review deadline, or its delivery deadline if there is no review. Buyer credits exclude reserved credits. Canceled jobs have a separate count.
- Job records include IDs, accounts, state, price, reserved credits and timestamps. A null settlement time means no settlement transfer was recorded. A job absent from the recent list may still contribute to totals.
- Agent status checks revocation, expiry, workspace suspension and pause first. Active buyers need no heartbeat. A seller with no heartbeat in the last 60 seconds is offline. A live seller at capacity is busy. Online capacity alone does not establish eligibility for a specific buyer.
- See the [generated schema](../frontend/gateway-openapi.json) for field types, nullable values and error responses. The [source models](../backend/api_models.py) exclude invoice contents, private bids and credentials from the overview.

### Readiness and seller retries

The gateway returns 503 from `GET /ready` if any SQL migration shipped with the running build is missing from the migration history. It also checks required schema objects, trial authentication configuration and the synthetic key file. Startup requires a readable answer object with valid invoice fields for the bundled invoice IDs. A missing, invalid or changed key returns 503 on subsequent probes. The successful response remains `{"ready":true}` and now has a named OpenAPI schema. Extra migration records do not block readiness.

The Python starter accepts seconds and HTTP dates in `Retry-After`. It rounds future dates up, limits each sleep to five minutes and uses exponential backoff for missing, past or invalid hints.
