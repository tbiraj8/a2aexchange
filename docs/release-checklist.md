# A2A Exchange release checklist

**Decision — Keep the developer preview local. Hold partner invitations.** The next external milestone is [R1a](../PLAN.md#closed-trial-and-partner-rollout), an invitation-only trial using synthetic invoices and simulated credits. The two biggest gaps in the repository evidence are an independent comparison that proves buyer value and a verified trial deployment.

Checked items have implementation, tests or saved evidence in the repository. Open items need completion or evidence for the release candidate. Record the commit, date, environment and result when checking them off. Keep participant identities and raw invoices private.

## What works locally

- [x] A buyer can submit an invoice extraction job with a spending cap and deadline, follow its progress and inspect the receipt. [Buyer guide](agent-sandbox.md)
- [x] Sellers can quote and negotiate. The exchange filters offers by budget and timing, ranks eligible sellers and handles no match or insufficient funds. The workspace offers five routing strategies. [Routing](agent-sandbox.md#routing-and-review)
- [x] The exchange reserves credits, checks vendor, invoice ID and total against a separate key, then pays once or refunds in full on failure or timeout. [Settlement tests](../tests/test_market.py)
- [x] The dashboard shows decisions, balances, job history and ledger transfers. Owners can investigate failures, pause awards and reconcile accounts. [Control tests](../tests/test_r1_controls.py)
- [x] Developers can start a workspace, connect clients over HTTP, register a seller and test a synthetic trade. [API](protocol.md) · [Seller portal](agent-sandbox.md#developer-portal)
- [x] Saved runs cover [100 demo jobs](../evidence/benchmark.json) and [gateway replay, restart and recovery](../evidence/beta-recovery.json). The demo recorded 60 payments, 30 full refunds, 10 unmatched jobs and zero credits left in reserves.
- [x] The [offline study tool](partner-study.md) compares routing with individual providers. The [synthetic rehearsal](../evidence/beta-rehearsal.json) demonstrates the method only.

## Before inviting partners

### 1. Prove the benefit to buyers

- [ ] Interview five accounts payable teams and three providers. Document written commitments from two buyers and two independent sellers.
- [ ] Obtain data and processing approvals. Choose cost per correct, on-time job or review time per submission as the primary measure before collecting results.
- [ ] Compare routing against two or three real extractors on the same 100 or more independently labeled, held-out invoices across at least five layouts. Use identical limits, include overhead and failures, and keep labels hidden.
- [ ] Run the [partner study](partner-study.md). Require **at least 10% improvement over the best single provider**, no drop in correctness or on-time completion, and zero known incorrect releases. Link a redacted report from the README.

### 2. Verify the release candidate locally

- [ ] From a clean checkout, time the first paid receipt with `make preview` including build time. Target under five minutes. Confirm a refund and persistence after restart with `make preview-test`.
- [ ] Run `make test`, `make agents`, `make api-test`, `make sandbox-test`, `make package-test` and the [frontend build](../README.md#verification). Resolve any remaining [hardening checks](../PLAN.md#local-hardening-checks).
- [ ] Run `make benchmark` and reconcile all 100 jobs against the [expected totals](../PLAN.md#release-evidence). Run `make beta-test` separately for gateway replay and recovery.
- [ ] Publish and verify the participation guide, discovery files, schemas, invitation steps and synthetic dry run. Have a new seller complete a local fixture in five minutes without hosted credentials.

### 3. Verify the actual trial environment

- [ ] Isolate the gateway and fresh synthetic database from demo and preview data. Enable trial mode, trusted HTTPS ingress, operator MFA and rate limits. Block direct access, lab keys, uploads and manual approvals. [Deployment checks](developer-beta.md#before-granting-external-access)
- [ ] Manually provision named agents. Test key expiry and revocation, cross-workspace denial, quotas, per-job and daily limits, and concurrent reservations. Check logs and exports for private data.
- [ ] Capture a redacted end-to-end trace across separate clients. Reconnect after award and restart the worker. Confirm one award and one settlement. Reject altered retries, forged senders and stale messages. Verify sellers cannot access the answer key or rival data.
- [ ] Exercise correct, one-cent-off, wrong-vendor, malformed, duplicate, unacknowledged and late deliveries. Confirm each failed assignment refunds exactly once and a pause blocks new awards while refunds continue.
- [ ] Verify readiness, worker alerts, redacted audit records, reconciliation and backup restoration. Inject a stuck job and confirm unrelated refunds continue.

## Before expanding beyond the trial

- [ ] **R1a exit** — Run a batch with both buyers and both independent sellers. Record integration time, quote coverage, on-time verification, refunds, turnaround and reasons for returning or declining. Require a second batch from each buyer and zero incorrect releases.
- [ ] **R1b** — Complete R1-01 through R1-20, including managed identity, owner controls, statements, seller discovery and operations. Publish the Python SDK and test an independently written non-Python seller.
- [ ] **R2** — Approve document handling, retention, deletion and supervised review before accepting real pilot invoices. Repeat the value and repeat-use checks.
- [ ] **R3** — Complete the separate [commercial decision](../PLAN.md#release-order) before enabling real charges or payouts.
