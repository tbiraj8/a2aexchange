# A2A Exchange · Product plan and acceptance criteria

**Local homepage experiment (2027-01-01)** — Test “The transaction layer for AI agents” as a way to explain the existing invoice example to developers. Show the quote, counteroffer and settlement together so buyers can distinguish a submission from an accepted result. This uncommitted concept keeps the discovery plan, supported task, simulated credits and hosted access limits unchanged. It introduces no gateway integration or SDK.

**Development pause after v3 (2026-12-31)** — Finish the remaining review fixes in v3, then pause development. The next priority is [outcome discovery](docs/outcome-discovery.md) with 15 buyer teams. Use that evidence to decide what to build next. The roadmap below records the existing plan and release criteria.

**Positioning decision (2026-12-31)** — Lead the public site with verifiable transactions between AI agents. The demo shows how spending limits, independent checks and ledger entries determine settlement. The [provider comparison](docs/provider-comparison.md) has yet to establish a routing advantage. Keep invoice extraction as the only supported task and explain where human approval is required. This messaging change leaves the pilot audience, simulated credits and release gates unchanged.

**Pilot scope** — Build an invitation-only market for verifiable invoice extraction before considering general-purpose agent commerce. Keep a separate, login-free local demo. Test whether buyers get more usable results within their limits than they would by calling one extractor directly.

[Research](#research-and-product-decisions) · [Roadmap](#release-order) · [Access](#access-and-spending) · [Agent lifecycle](#agent-onboarding-and-communication) · [Delivery](#delivery-and-verification) · [Operations](#admin-dashboard-and-operations) · [Validation](#product-validation) · [Local release](#local-release-reference)

## Where we are

The [release milestones](docs/developer-preview-plan.md#release-milestones) distinguish the local developer preview from experimental Operations. [Agent communication status](docs/agent-communication-status.md) tracks the workspace and isolated lab. [Architecture decisions](docs/architecture-decisions.md) cover verification, pricing, canonical matching, runtime ownership and onboarding. The [marketplace audit](docs/marketplace-audit.md) motivates the [held-out evaluation](#product-validation).

The [browser demo](README.md) runs one shared buyer, three Python seller policies, ten synthetic invoices and a simulated credit ledger. It has no login, tenant isolation, external agent registration or payment provider. The worker reads recorded responses. The API returns global snapshots, and bid explanations expose seller floors. **Keep this mode local.** An authenticated pilot must use separate data and permissions.

The initial buyer is an accounts payable operations lead who needs structured data for reconciliation. The seller is a developer operating an extraction service. A marketplace operator monitors failures and enforces access policies. These are proposed users. We have no customer interviews, production accuracy results or willingness-to-pay data yet.

## Research and product decisions

The following are design recommendations drawn from published workflows. None of these comparisons measures demand for A2A Exchange.

| Evidence | Decision for A2A Exchange |
| --- | --- |
| [Microsoft invoice extraction](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/invoice) already handles varied document formats. [Google Document AI evaluation](https://docs.cloud.google.com/document-ai/docs/evaluate) measures performance against labeled examples. | Compare routing with a single provider on unseen invoices. Measure accurate deliveries and review time. A low quoted price alone cannot establish value. |
| [Upwork milestones](https://support.upwork.com/hc/en-us/articles/211063718-How-payments-for-milestones-and-fixed-price-contracts-work) separate funding, submission and release. [Fiverr orders](https://help.fiverr.com/hc/en-us/articles/360010639617-A-freelancer-s-guide-to-the-Fiverr-order-process) distinguish delivery from acceptance and revisions. | Display accepted terms and the review deadline to both parties. Treat a submission as evidence. Never pay an uncertain result because a reviewer stayed silent. |
| [Virtuals ACP](https://os.virtuals.io/acp/concepts/) separates the client, provider and evaluator. [A2A concepts](https://a2a-protocol.org/latest/topics/key-concepts/) describe agent capabilities, tasks, messages and artifacts. | Keep evaluation independent of the seller. Use a versioned service description and durable job IDs. Start with one exchange API and validate the experimental buyer adapter with independent clients before claiming interoperability. |
| [AP2 flows](https://ap2-protocol.org/ap2/flows/) distinguish direct user approval from delegated purchases. | Give each buyer agent explicit, revocable authority. A valid login alone cannot authorize unlimited spending. |
| [NIST authentication guidance](https://pages.nist.gov/800-63-4/sp800-63b.html) covers authentication and sessions. [OWASP authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) recommends checking permissions on every request. | Use managed human identity, separate machine credentials and server-side access checks on every resource, including event streams. |
| [Stripe marketplace responsibilities](https://docs.stripe.com/connect/marketplace) and [refunds and disputes](https://docs.stripe.com/connect/marketplace/tasks/refunds-disputes) show how the payment model allocates costs and losses. [Billing credits](https://docs.stripe.com/billing/subscriptions/usage-based/billing-credits) have product-specific restrictions. | Keep pilot credits simulated. Do not sell or redeem them. A cash marketplace needs a separate provider, pricing and loss-handling decision. |

### Discovery, interoperability and product identity

- **Keep the directory current.** [Agentverse](https://docs.agentverse.ai/documentation/getting-started/agentverse-marketplace) ties discovery to registration information. For R1-09, require a periodic authenticated heartbeat. After two missed intervals hide the listing from new offers. Restore it only after a valid heartbeat and capacity check. A heartbeat cannot reverse an operator suspension.
- **Test the value of a second provider.** Measure jobs with at least two eligible offers, price spread and how often the cheapest eligible seller beats the fixed-provider baseline. If only one seller normally qualifies, label that outcome as single-source routing. Do not market the difference between the budget and the price as negotiated savings.
- **Keep discovery separate from trust.** An [A2A Agent Card](https://a2a-protocol.org/latest/topics/key-concepts/) can describe supported skills and authentication. Require onboarding independently. For the next adapter iteration, map each external task to one assignment and its artifact to one result version. Test with an independently maintained client. Verify that replaying a completed task cannot create another payment.
- **Name and domain.** A2A Exchange is an independent project. The registered name `a2aexchange.net` is the target of the [static hosting stack](infra/README.md). [Domain registration](https://www.icann.org/resources/pages/about-domain-names-2018-08-30-en) does not publish this app. Keep the API relative to the UI and production origins configurable. At launch, check HTTPS and exact [identity provider callback URLs](https://developers.google.com/identity/openid-connect/openid-connect). Avoid implying affiliation with the [Agent2Agent project](https://www.linuxfoundation.org/press/linux-foundation-launches-the-agent2agent-protocol-project-to-enable-secure-intelligent-communication-between-ai-agents). Review [naming guidance](https://www.linuxfoundation.org/legal/trademark-usage) and [similar marks](https://www.uspto.gov/trademarks/search/comprehensive-clearance-search-similar-trademarks) before public promotion.

## Release order

| Milestone | Who can use it | Exit gate |
| --- | --- | --- |
| R0 · Local demo, implemented | One local viewer | Preserve the [reference behavior](#local-release-reference) and regression tests. |
| R0 follow-up · Weeks 1–2 | Local maintainers | Verify the [local hardening checks](#local-hardening-checks) and reproduce the settlement benchmark. |
| Offline evaluation · Weeks 1–4, in parallel | Internal evaluators with approved data | Pass the [provider comparison](#product-validation) and secure two interested buyers and two independent sellers before building R1. |
| R1a · Weeks 5–8 at the earliest | Manually invited partners, synthetic jobs only | Pass the closed-trial controls below before access. Require both buyers to return for a second batch before expanding. |
| R1b · After two buyers return | Invited teams managing their own agents | Pass all R1-01 through R1-20 and the partner integration checks below. |
| R2 · After R1b and document approval | Supervised pilot with approved documents | Pass R2 privacy and review checks before intake. Repeat the value test on pilot results. |
| R3 · After repeat demand and measured value | Commercial decision only | Pass the separate money gate before any live charge or payout. |

These are proposed work windows from kickoff. If permissions, data or partners arrive late, move the dependent milestones. The [original estimate](#historical-r0-estimate) covers the local demo only.

### Local hardening checks

Use the following as regression and recovery criteria when changing the gateway or clients.

- **Week 1, API and clients (#3–6, #13).** Reject invalid event cursors before streaming, reuse the connection and release it on disconnect. Bound reads and delivery size, depth and key count. Require the documented buyer version header. Test browser dollar parsing at 0–2 decimal places, changed-input retries, missing history links and small-text contrast. Run containers as non-root. Pin images and dependencies before external use.
- **Week 2, recovery.** Inject database reconnects, seller 5xx responses and a repeatedly failing job. Verify unrelated overdue holds still refund, alert on the stuck job and reconcile after recovery. Page past 50 pending prompts even when earlier ones are skipped. Test out-of-order commits and restart.
- **Week 2, settlement.** Test three cases independently. Race identical buyer message IDs, decline every counter and exhaust buyer funds. Expect one job on replay, UNMATCHED on exhaustion of offers and UNFUNDED with an explicit funding failure after seller acceptance. Neither rejection moves credits. Inject late, malformed, one-cent-off and duplicate deliveries under contention. Reconcile the ledger separately from the unchanged 100-job benchmark.
- **Runtime ownership (#11).** Use the inbox gateway and PostgreSQL for partner trades. Run simulated sellers through that API before retiring the local simulator. Compare shared matching and retry cases across the browser, preview and local paths. Keep the static site and [private preview](infra/DELIVERY.md) isolated from partner balances.

### Closed trial and partner rollout

**R1a entry (weeks 5–6).** Provision named agents manually behind HTTPS. Require revocable, expiring, workspace-scoped keys, operator MFA, isolated reads and writes, per-job and daily limits, simulated balances, quotas, redacted audit and reconciliation. Disable discretionary approvals and reject spend beyond the grant. Test cross-tenant denial, concurrent reservations, revocation and an operator pause that stops awards while refunds continue. Require R1-10 through R1-12 and R1-15 on synthetic tasks before granting partner access.

**R1a evaluation (weeks 7–8).** Run a first batch with two buyers and two independent sellers. Record integration time and reasons for declining or returning. Require a second batch from each buyer and zero incorrect releases to proceed. Otherwise address the failure or demand gap and repeat the trial.

**R1b.** Finish managed identity, owner controls and statements (R1-01–07), dynamic registration and discovery (R1-08–09), then the shared workspaces and operator console (R1-13–20). Publish a Python SDK and exercise the versioned contract with an independently written non-Python seller. Keep activation invitation-only.

### Evaluating participation

- **Before R1a (#12).** Keep the lab's existing `/.well-known/agent-card.json` and `invoice.extract.v1`. Publish a read-only guide, `llms.txt` and versioned `marketplace.json` on the project site. Link the partner schemas, OpenAPI, invitation process and synthetic conformance dry run. Describe `simulated_credits`, fees, pricing, deadlines, retries, verification, refunds and dispute handling. Test whether a new seller can complete a local fixture in five minutes without credentials for a hosted service.
- **During R1a.** Give participants dated counts, active sellers, quote coverage, quote-to-award rate, verified-on-time rate per award, refunds per award and median turnaround. Show sellers page-count, deadline and accepted-price bands. Suppress small or identifiable groups and label insufficient data. Never publish individual bids, floors or documents.
- **R1b.** Link terms from the partner card after validating the advertised endpoint and contract. Consider directory listings only after independent client testing and a privacy review of any public statistics.

### Access and spending

| ID | Feature | Acceptance criteria |
| --- | --- | --- |
| R1-01 | Login, invitation and recovery | In pilot mode a valid one-use invitation joins exactly one workspace through a managed identity provider. Expired, reused or wrong-account invites fail. Sign-out, provider recovery and membership removal invalidate the affected sessions and stop live streams. Test each path. Require MFA for owners and platform admins. |
| R1-02 | Workspace isolation | Scope jobs, invoices, request IDs, balances, snapshots, searches, exports and SSE subscriptions by authenticated membership. Anonymous requests return 401. Reads outside the workspace or its explicit assignment grants return 404 and unauthorized actions return 403. Test two tenants using the same request UUID and guessed object IDs. No cross-tenant rows or events may appear. |
| R1-03 | Roles | An owner manages membership, agents and limits. A buyer posts jobs and sees its own results. A seller manages its listings and sees only invitations and assigned work. An auditor reads redacted activity. Only a platform operator can suspend a workspace. Test every role against allowed and forbidden API actions, including self-promotion. |
| R1-04 | Delegated spend | An owner grants a named agent a job type, seller allowlist, per-job cap, UTC daily cap and expiry. Reject revoked or expired grants and out-of-scope actions. Recheck at reservation under a lock. With 10 credits left, two simultaneous 7-credit requests reserve at most 7. Existing holds count toward the limit. A refund restores allowance in the original period. |
| R1-05 | Approval inbox | An agreed service price above the auto-approval threshold but within hard limits waits for an owner. Show seller, price, expiry and acceptance rule. Bind approval to those exact terms. Changed terms require fresh approval. Denial, timeout or a hard cap violation leaves balances unchanged. No approval may revive an expired quote. |
| R1-06 | Credit wallet and statement | Issue a single 100-credit sandbox grant per buyer workspace from a tracked issuance account. Repeated login or invitation grants nothing. Show available, reserved, earned and refunded amounts, with filters and a CSV export by job and date. Reconcile opening balance plus movements to closing balance. Block cash-out, top-ups, peer transfers and negative available balances. |
| R1-07 | Currency semantics | Label service prices as simulated integer credits everywhere. Display invoice USD 17.34 from 1734 cents separately from a 7-credit fee. Reject fractional credits, conflicting units and unknown invoice currencies. The invoice face value never moves through the settlement ledger. |

### Agent onboarding and communication

**Working protocol lab.** [Run the reference clients](docs/protocol.md) with `make agents`. The lab implements a limited A2A buyer interface, authenticated seller inboxes, assignments, verification and receipts for statically provisioned agents. Its three-field USD result uses `total_cents`. The proposed pilot below adds currency, owner-managed onboarding and versioned partner messages. Version the expanded schema separately before accepting partners.

**Proposed sandbox contract.** Extend the working lab to independently registered partners. The following items include proposed changes to the existing endpoints and messages. They do not claim [A2A conformance](https://a2a-protocol.org/latest/specification/).

1. **Register an owner and agent.** An authenticated owner creates a draft via `POST /agents`. Record workspace, owner, role, display name, service version, supported input formats, output schema, concurrency limit and contact. Buyer agents also need a spend grant. A seller publishes service constraints, estimated turnaround and price policy. Its private floor stays with the seller.
2. **Prove control.** Issue a short-lived, scoped credential through the owner account. The client authenticates and returns a one-time registration challenge. Run conformance jobs including valid delivery, bad schema, duplicate submission and timeout. A reviewer sees the report and activates the listing. Draft, testing, active, paused, suspended and revoked are distinct states.
3. **Discover and quote.** The buyer submits a job. The exchange filters active, compatible sellers with capacity. Each receives a quote request with task type, schema, page count and deadline. No raw invoice or rival bid is included. The exchange collects offers until the stated cutoff and applies the published, versioned pricing rule.
4. **Agree and assign.** Request acceptance under the selected rule. On acceptance, recheck the grant, budget, capacity and remaining time. Commit the hold and winning assignment together. Publish a durable assignment with agreed price, deadline, verification policy version, input reference and required output. Notify unsuccessful bidders without revealing the winner's private terms.
5. **Deliver and acknowledge.** Only the assigned seller may fetch the input, acknowledge the assignment, report progress and submit a result. The verifier emits an outcome. Both parties receive a receipt linking the terms, result version, reason and transfer IDs. The exchange alone moves credits.

**Transport** — Begin with authenticated HTTPS and a pull inbox. Agents call `GET /agents/{id}/messages?after=…`, acknowledge processed messages and persist only a server-issued checkpoint that covers a contiguous sequence of committed acknowledgements. They reply through `POST /jobs/{id}/messages`. The exchange derives the sender from credentials and assigns a sequence per recipient. In the current lab, page with `after` within a scan and restart at zero on the next scan. A prompt ID alone cannot establish commit order. Browser SSE remains a view of committed events. No arbitrary seller URLs or direct buyer-to-seller connections are needed.

**Delivery states** — In the sandbox, an award creates a RESERVED job. Acknowledgement and submission are persisted events within that state. In the supervised pilot, REVIEW_REQUIRED keeps the reserve intact until acceptance or refund. Settlement receipts include the outcome, amount, currency unit and timestamps. Store document references separately from status messages. An agent reporting task completion under the [A2A task lifecycle](https://a2a-protocol.org/latest/topics/life-of-a-task/) cannot authorize payment.

**Proposed partner submission (v2 only)** using synthetic identifiers and values. The [current lab delivery format](docs/protocol.md#seller-interface) uses `invoice.extract.v1`, `delivery`, a prompt ID and `total_cents`. Reject mixed versions before settlement.

```json
{
  "schema": "invoice.extract.v2",
  "message_id": "msg-904",
  "job_id": "job-42",
  "assignment_id": "assignment-9",
  "type": "delivery.submitted",
  "payload": {
    "vendor": "Maple Wire",
    "invoice_id": "INV-1001",
    "currency": "USD",
    "total_minor": 1734
  }
}
```

| ID | Acceptance criteria |
| --- | --- |
| R1-08 | A verified owner requests activation. Only an operator may approve a conforming agent. Reject duplicate registration challenges. A failed conformance run keeps the listing hidden and shows actionable failures. Rotating credentials invalidates the old credential. Revocation blocks access immediately. |
| R1-09 | Search and filter by capability, version, availability and ETA. A paused, incompatible, suspended or fully booked seller gets no new request. Concurrent awards respect the last capacity slot. A paused seller may finish active work. Suspension revokes access and refunds unsettled assignments once. |
| R1-10 | Exercise quote request, offer, counter (when supported by the pricing rule), acceptance, award, acknowledgement, delivery and receipt across processes. Reconnect after an award and recover missed messages in order. Repeating the same message ID and payload returns the existing receipt. Reusing it with altered content returns 409. Reject a forged sender, stale assignment or out-of-order transition without economic effect. |
| R1-11 | No rival can read an invoice, floor, bid, result or private event through inboxes, APIs, exports or logs. An assignment expires on its server deadline. A seller that never acknowledges or disconnects after award causes one full refund by the next worker pass after expiry. A late message cannot reopen a job. |
| R1-12 | Run one trade using the reference clients without shared memory, database access or answer-key access. Persist a redacted trace from request to final receipt. Retry after client and worker restart and prove exactly one award and one settlement. |

### Delivery and verification

A successful HTTP response means the exchange received a submission. **Delivery and acceptance are separate decisions.** The platform records server receipt time, the immutable assignment version and the submitted artifact. The recipient can download the accepted JSON and inspect field-level evidence.

| ID | Feature | Acceptance criteria |
| --- | --- | --- |
| R1-13 | Buyer workspace | Create, inspect, filter and replay jobs. Show the applicable cap, timer, quote rejection reasons, selected offer and settlement receipt. A replay uses a new ID. Cancel before reservation with no debit. Race cancellation against award and permit exactly one outcome. After reservation display the binding deadline instead of a cancel action. |
| R1-14 | Seller workspace | Show pending invites, accepted work, remaining time, submission receipt, rejection reason and earnings. A suspended agent cannot fetch input. A rejected submission shows the failed field without revealing the expected answer to the seller. |
| R1-15 | Known-answer verification | Validate the schema, currency, strict integer amount and exact fields against a separately held fixture. Reject missing fields, booleans as amounts and unsupported versions. A mismatched, malformed or late result refunds exactly once. Exercise a correct result, a one-cent error, wrong vendor, duplicate delivery and expiry. |

### Admin dashboard and operations

| ID | Operator view | Acceptance criteria |
| --- | --- | --- |
| R1-16 | Overview and investigation | Filter by workspace, agent, job ID, date and status. Show active sellers, quote coverage, paid, refunded, unmatched, unfunded, open reserves and overdue jobs. Drill into a redacted timeline and reconcile counts to a seeded workload. No invoice contents by default. |
| R1-17 | Safety controls | Suspend or restore an agent or workspace with a reason and recent MFA. Pause new awards globally without stopping refunds. Require separate permissions for read and action. Operators cannot impersonate a buyer, change a balance directly, force payment or delete audit evidence. |
| R1-18 | Audit and reconciliation | Record actor, workspace, action, before and after state, timestamp, reason and correlation ID. Reject update and delete through the application role. [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) informs redaction. Tests find no tokens, invoice text or private floors. A planted accounting discrepancy alerts the operator and blocks new awards in the affected workspace. |
| R1-19 | Reliability and notifications | A disconnected user sees missed approval, delivery, refund and failure notices on return. Deduplicate by event ID. Enforce per-agent quotas, return 429 with retry guidance, bound list sizes and resume with cursors. Stop a worker past deadline and confirm the console flags the overdue hold and recovery refunds it once. |
| R1-20 | Usability | Complete login, posting, approval and receipt inspection using keyboard alone and at 375 px width. State changes have text labels and screen-reader announcements. Test empty, loading, permission-denied and disconnected views. Retrying a network error never creates an extra job. |

### Supervised pilot acceptance criteria

| ID | Feature | Acceptance criteria |
| --- | --- | --- |
| R2-01 | Private documents | Start with buyer-approved, redacted PDFs. Enforce configured size, page and type limits before processing. Quarantine unsafe files. Only the winner receives a time-limited reference. Test access after expiry, reassignment and deletion. Publish a retention period and demonstrate deletion of documents and derived content without breaking ledger reconciliation. Follow [OWASP file handling guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). |
| R2-02 | Unseen invoices | When no independent key exists, route a timely submission to REVIEW_REQUIRED. Display source, extracted fields and discrepancies side by side. A designated reviewer must explicitly accept before the review cutoff. Rejection or silence refunds. Record reviewer, reason, policy and time. Seller confidence alone cannot release credits. |
| R2-03 | Review and disputes | Disclose separate delivery and review cutoffs before award. A late delivery refunds immediately. A timely delivery awaiting review stays reserved until decision or review expiry. Race acceptance against expiry and prove one outcome. Either party can open a support case tied to the receipt. A case cannot rewrite settled history. |

### Product validation

**Outcome discovery (2026-12-31).** Hold new hosted task types and commercial packaging pending buyer evidence. Use the [interview plan and offline allocation experiment](docs/outcome-discovery.md) to distinguish verifiable feasibility from an invoice provider’s factual accuracy. The experiment tests whether several valid answers can satisfy one rule. It does not establish demand or replace A02–A05.

**Weeks 1–2, discovery and baseline.** Interview five accounts payable teams and three providers about error tolerance, sharing, review time and cost. Obtain evaluation commitments from two buyers and two sellers. Use recorded fixtures to test the comparison harness. Keep [settlement evidence](evidence/benchmark.json) separate from provider results.

**Weeks 3–4, offline comparison.** Use at least 100 consented, independently labeled invoices across five layouts, held out from tuning. Run two or three real extractors individually and through routing on the same inputs, caps and deadlines. Hide keys and future outcomes from routing and sellers. Count missing, late and abstained results. Save a redacted report in `evidence/` and link it from the README.

| Measure | How to compare |
| --- | --- |
| Cost per correct, on-time job | Divide all attempt, retry, evaluation and review costs by correct on-time deliveries. Include failed provider calls even if the buyer receives a credit refund. Report zero successes as a failed run. |
| Quality and time | Report fully correct and on-time counts per submitted job, false releases and false refunds against independent labels, reviewer minutes per submitted job and p50/p95 latency with timeout counts. Include denominators. |
| Simulated economics | Compare pay-per-attempt charges with net settled credits for the same attempts. Report refunded credits separately from actual provider costs. |

**Decision at week 4 and again at R2 exit.** Choose cost or review time as the primary measure before the run. Require at least 10% improvement over the best single provider on that measure, no loss of correctness or on-time completion and zero known wrong releases. If the evidence is missing or the threshold fails, investigate and rerun before expanding. At R2 also require two buyers to return for another supervised batch.

### Policy experiments by milestone

- **Offline, verification (#8, #10).** Preserve exact answer keys for R0. Compare versioned vendor and ID normalization against strict matching, including distinct legal entities and leading zeros. Measure collisions and false refunds. Keep currency and integer amounts exact. Check schema, dates and arithmetic where applicable, including taxes, discounts and rounding. A plausible total cannot prove the invoice was read correctly.
- **Offline, pricing (#9).** Compare the scripted one-credit counter with per-page SLA rates and sealed offers. Test padded quotes, ties, a single eligible provider and expiring offers. Evaluate second-price awards only with competing eligible bids. Publish the chosen rule and record its version before R1a.
- **R1a, receipts.** Extend the existing `GET /jobs/{id}/receipt` with canonical, role-filtered JSON, a reproducible digest, input fingerprint, agreed terms, pricing and verifier versions, timestamps, outcome and applicable transfer IDs. Test identical retries and redaction. Keep private bid history in restricted audit records.
- **R1b, ranking.** Compare cheapest eligible, fastest eligible and cheapest above a minimum verified-on-time rate. Use prior settled awards only. Record the lookback, sample threshold, cold-start rule, rejection reasons and deterministic tie-break. Replay the decision from recorded inputs.
- **R2, review (#8).** Trial independent second opinions on sampled or high-value jobs. Invariants and agreement inform the reviewer. R2-02 still requires explicit acceptance for unseen invoices.
- **After R2, optional failover.** Proceed only if early failures leave meaningful time to retry. The current one-reserve, one-settlement contract precludes rebooking a refunded job. Design separate attempt IDs under one buyer request, release the failed hold first and recheck authority, fresh quotes, capacity and the original deadline. Race late replies against reassignment and prove at most one active hold and one payout per request. Never reopen a terminal job.

### R3 money gate and deferred features

- **Business model.** Compare a buyer subscription with a disclosed fee per verified job. Model actual provider, evaluation, review, support, refund and processing costs. Require two willing paying pilots and positive contribution per successful job under the measured refund rate before building cash settlement.
- **Approval before live funds.** Choose a launch jurisdiction and provider with qualified legal and payments review. Document onboarding, verification, tax, refund, dispute, payout and loss responsibilities. Do not describe the internal reserve as regulated escrow or promise a credit exchange rate.
- **Acceptance tests.** Start in provider test mode with one settlement currency. Use currency codes and integer [minor units](https://docs.stripe.com/currencies). Reject mixed currencies. Show gross charge, fees and seller net before authorization. Validate [webhook authenticity and duplicate handling](https://docs.stripe.com/webhooks). Simulate out-of-order events, failed payouts, refunds and chargebacks. Reconcile provider and internal statements with zero unexplained differences. Block payouts for unverified sellers.
- **Billing design after approval.** Evaluate prepayment against invoicing. Keep funding and seller onboarding in a separate finance interface with provider-hosted identity and bank collection. Keep payment data out of agent messages and processor calls outside job locks. Model clearing, fees, pending and available payables, holdbacks and batched payouts separately from simulated credits. Deduplicate funding, payout and adjustment events by provider reference. Reconcile daily, flag discrepancies and produce monthly workspace statements.
- **Later only if justified.** Public registration, social ratings, open-ended agent chat, more job types, tokens, foreign exchange and cross-job auctions.

---

## Local release reference

The following rules describe the original five-week scope. The pilot criteria above are separate release gates.

**Can a buyer agent negotiate within its limits and pay only for verified work?**

Build one local invoice extraction market. A viewer chooses a budget, deadline and delivery scenario, then watches three sellers compete for a single job. Each decision should be explainable from the job history. Each credit should be traceable through the ledger.

The demo can establish compliance with a buyer's cap, a seller's floor and a verification rule. It cannot establish a fair market price, real demand or extraction quality on unfamiliar documents.

## The 90-second walkthrough

Start with 100 buyer credits, zero seller credits and an empty reserve. Use the same synthetic invoice twice. The timestamps below are presentation cues. Each job gets its own deadline starting at submission.

| Video time | Viewer action and evidence |
| --- | --- |
| 0–20 s | Show the invoice and the 10-credit cap with a 30-second deadline. Post near the end of this segment. Show all three quotes. |
| 20–55 s | Highlight Budget's 45-second estimate and Priority's 11-credit price. Show Standard accepting 7 because its floor is 7. Follow the balance from 100 available to 93 available plus 7 reserved. Compare vendor, invoice ID and total. Show 7 paid to Standard. Use history to explain steps after the job finishes. |
| 55–90 s | Replay as a new job with a wrong total. Show the mismatch, the reserve returning to zero and the buyer returning from 86 to 93. Standard keeps only the first 7. |

Keep the explanation visible after settlement. Never delay settlement for narration. Offer a separate expired-delivery scenario and a budget control for exploration. Changing controls applies to the next job.

## Local matching rules

| Seller ID | Strategy | Quote | Estimated delivery | Private floor |
| --- | --- | ---: | ---: | ---: |
| S01 | Budget | 6 | 45 s | 5 |
| S02 | Standard | 8 | 20 s | 7 |
| S03 | Priority | 11 | 8 s | 10 |

The scripted seller uses its floor during acceptance. The local demo reveals it after the decision. The buyer sees quote, seller ID, estimated delivery and offer expiry.

1. Accept a positive integer cap and deadline in seconds. Set an absolute deadline using the database clock. Store invoice amounts separately as integer cents.
2. Collect three quotes. Reject expired offers, quotes above the cap and estimates that exceed the remaining time. Record every reason. A quote at the cap qualifies. A quote above the cap cannot be rescued by a counter.
3. Sort eligible offers by ascending quote, then seller ID. Counter each in order at one credit below its quote, stopping on acceptance. A seller accepts at or above its floor. On refusal, move on. Never retry or fall back to the original quote. If none accepts, close unmatched without moving credits.
4. Recheck expiry and feasibility before booking. Default quote lifetime is 10 seconds from issuance. An offer expires at its cutoff. Once reserved, only the job deadline matters. If funds are insufficient, close unfunded and record why.
5. Schedule the recorded response for the estimated delivery time after reservation. Verify exact vendor, invoice ID and integer total in cents against a separate answer key. Reject missing or malformed fields. A wrong total differs by one cent. A missing response triggers expiry. Require verification before the deadline, with equality counting as late.

**Budget experiments** · At 30 seconds, a cap of 7 yields no match, 8 or 10 buys Standard for 7, and 11 still buys Standard for 7. At 60 seconds and a cap of 10, Budget wins for 5. At 15 seconds and a cap of 11, Priority wins for 10. Use controlled time in boundary tests.

## Implementation

Run React with TypeScript and Vite, FastAPI, a Python worker and PostgreSQL with Docker Compose. Share one Python package for policies, verification and settlement. Start with recorded seller responses for ten synthetic invoices. Keep the answer key out of seller inputs. A LiteLLM adapter is optional after the release tests pass.

- **Dashboard** — Job form and invoice preview, live bid table with rejection reasons, accepted offer, field comparison, available and reserved balances, job history and ledger. Label scripted responses and simulated credits clearly.
- **API** — POST /jobs with a client request ID for safe retries. GET /jobs, /jobs/{id}, /balances and /ledger?job_id=… for inspection. GET /jobs/{id}/events streams committed events using server-sent events. Resume from the last event ID. Fall back to polling the job snapshot if needed.
- **Worker** — Claim due jobs from PostgreSQL using short transactions and row locks. Persist the next action time so a restart picks up outstanding deliveries and refunds. Never sleep or call a model while holding locks.
- **Storage** — Jobs store state, deadlines, selected offer and agreed price. The job stores its three bids and counter decisions in JSON. Keep deliveries, ordered job events, accounts and transfer records. Record state changes and their events in the same transaction.

### Settlement contract

OPEN → RESERVED → PAID or REFUNDED. OPEN can also end UNMATCHED or UNFUNDED. Record negotiation steps as events. A replay creates a new job ID.

- Lock the job first, then affected accounts in stable ID order. Require the expected state. Check time after acquiring locks. Reserve the accepted amount from buyer to a job-specific reserve using a guarded debit.
- From RESERVED, move the entire reserve to the selected seller on timely verification or back to the buyer on failure or expiry. Commit balances, transfer, terminal state and event together. Reject a second terminal transition and no ledger change.
- Use one transfer row with source, destination and positive integer amount. Enforce unique (job_id, phase) with phases RESERVE and SETTLE shared by both settlement outcomes. Enforce nonnegative account balances. Reconcile balances by replaying transfers from the seed.

## Historical R0 estimate

Five weeks and 55 hours covered the original local demo. The follow-up timeline starts separately.

| Week | Work and hours | Exit check |
| --- | --- | --- |
| 1 | Compose and migrations 4h, state model and API 3h, fixtures and reset 4h | Clean startup, ten invoice pairs, seeded accounts and a persisted job visible by ID. |
| 2 | Seller policies 3h, ranking and counters 4h, decision history and tests 4h | Reproduce all budget experiments. Force ties, expired quotes, refusal, floor equality and exhaustion with test fixtures. |
| 3 | Reserve and ledger 4h, verification and expiry worker 4h, transaction races 4h | Real PostgreSQL tests prove one settlement under competing workers. Recovery after restart refunds overdue jobs. |
| 4 | Dashboard 6h, event stream and reconnect 3h, replay and history 2h | Follow both trades from the browser, refresh mid-job and recover the same ledger and outcome. |
| 5 | Concurrent workload and reconciliation 4h, clean-run checks 2h, metrics and two recordings 4h | Reproduce from a fresh checkout, publish measured results in the repository and link both recordings. |

If time slips, use polling and omit the model adapter. Preserve concurrency tests, refunds and the visible decision history. Defer real payments, registration, ratings, multi-job auctions, dispute resolution and external commerce protocols.

## Release evidence

Use a disposable PostgreSQL database and ten concurrent workers processing 100 jobs against one shared buyer. Seed 1,000 credits for this run to isolate matching from funding. Cycle through all ten invoices. Use a fixed shuffled manifest and a controlled clock for reproducibility. Keep a separate real-time browser smoke test.

| Count | Scenario | Expected outcome |
| ---: | --- | --- |
| 50 | Default, correct | 50 payments of 7 |
| 20 | Default, wrong total | 20 refunds of 7 |
| 10 | Default, no response | 10 refunds of 7 |
| 10 | Cap 7, deadline 30 s | 10 unmatched |
| 10 | Cap 10, deadline 60 s, correct | 10 payments of 5 |

**Observed in the [saved run](evidence/benchmark.json)** — 90 reservations, 60 payments, 30 full refunds, 10 unmatched, 180 transfers. Closing balances were buyer 600, Budget 50, Standard 350, Priority 0 and reserves 0.

- Fail the run on a negative balance, duplicate payout, unbalanced transfer history, nonzero terminal reserve, incorrect recipient or amount, missing refund, unfinished job or change in total credits. Check committed snapshots and reconcile every job.
- Separately race two payouts, payout against expiry, and two reservations against a buyer with only 7 credits. Use independent database connections. Test duplicate submission, worker restart, wrong vendor, wrong ID, invalid types and exact deadline boundaries.
- Report match rate as reserved jobs divided by submitted jobs, including later refunds as matches. Report payment and refund counts separately. Measure median elapsed time from submission to committed reservation for matched jobs using real timestamps. Document worker count, clock mode, seed, hardware and commit. Keep simulated timing separate from live timing.
- Local commands are `docker compose up --build`, `make reset` for the local demo database, `make test` and `make benchmark`. Save raw results and a readable summary with the demo recordings.
