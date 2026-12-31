# A2A Exchange release checklist

**Decision — Keep the hosted workspace restricted to internal testing. Hold partner invitations.** The next external milestone is [R1a](../PLAN.md#closed-trial-and-partner-rollout), an invitation-only trial using synthetic invoices and simulated credits. The two biggest gaps in the repository evidence are an independent comparison that proves buyer value and completion of the hosted trial checks.

Checked items have implementation, tests or saved evidence in the repository. Open items need completion or evidence for the release candidate. Record the commit, date, environment and result when checking them off. Keep participant identities and raw invoices private.

## Documentation review for each change

- [ ] Follow the [documentation and contract checklist](../CONTRIBUTING.md#documentation-and-contracts). Check user instructions, current decisions, runbooks, examples and screenshots against the candidate.
- [ ] For gateway changes, verify the exported OpenAPI file matches the checked-in artifact and run the contract tests. Record any migration steps and distinguish local validation from deployed behavior.

## Implementation order

**Next iteration — A02.** Take one ID at a time. Check existing code and tests first, implement the missing behavior, run the acceptance checks and update the [iteration log](#iteration-log). Check the box only on passing evidence. Move the pointer to the next available ID. Recheck affected items when the candidate changes.

| Complete through | Decision unlocked |
| --- | --- |
| A05 | Start R1 implementation after independent validation |
| C07 | Invite named partners for synthetic trades only |
| D02 | Proceed with owner-managed onboarding |
| E09 | Enable agent management for invited teams |
| F03 | Accept approved documents under supervision |
| F04 | Evaluate a paid pilot |
| G04 | Enable only the approved commercial scope |

If partner commitments or approved data are pending, record the blocker and continue independent local checks in B. Keep dependent releases closed. [PLAN.md](../PLAN.md#release-order) defines the full acceptance criteria.

## What works locally

- [x] A buyer can submit an invoice extraction job with a spending cap and deadline, follow its progress and inspect the receipt. [Buyer guide](agent-sandbox.md)
- [x] Sellers can quote and negotiate. The exchange filters offers by budget and timing, ranks eligible sellers and handles no match or insufficient funds. The workspace offers five routing strategies. [Routing](agent-sandbox.md#routing-and-review)
- [x] The exchange reserves credits, checks vendor, invoice ID and total against a separate key, then pays once or refunds in full on failure or timeout. [Settlement tests](../tests/test_market.py)
- [x] The dashboard shows decisions, balances, job history and ledger transfers. Owners can investigate failures, pause awards and reconcile accounts. [Control tests](../tests/test_r1_controls.py)
- [x] Developers can start a workspace, connect clients over HTTP, register a seller and test a synthetic trade. [API](protocol.md) · [Seller portal](agent-sandbox.md#developer-portal)
- [x] Saved runs cover [100 demo jobs](../evidence/benchmark.json) and [gateway replay, restart and recovery](../evidence/beta-recovery.json). The demo recorded 60 payments, 30 full refunds, 10 unmatched jobs and zero credits left in reserves.
- [x] The [offline study tool](partner-study.md) compares routing with individual providers. The [synthetic rehearsal](../evidence/beta-rehearsal.json) demonstrates the method only.

## Before inviting partners

### A · Prove the benefit to buyers

The [application form and private review tool](../infra/pilot/README.md) support recruitment. A submitted form counts as interest only. Before publication verify the contact mailbox, reviewer access, deletion and storage policy. Include the [MIT License](../LICENSE) in release bundles.

Use the [discovery guide](outcome-discovery.md) to track platform interviews separately from the existing A02 commitments. For A02 ask about the last difficult invoice, current provider, review minutes, missing fields, rejection evidence and what the team would pay to avoid a repeat. Record interview counts and explicit written commitments separately. Do not publish participant identities.

For A03–A05 preserve the registered primary comparison. Include separate diagnostic runs for a direct extractor, that extractor with verification, routing with verification, and bidding with routing and verification. Use the same limits and count the costs of every call. If bidding adds no measurable benefit, test verification and receipts as the primary value proposition before expanding the market.

- [x] **A01 — Rehearse locally.** Run `make rehearsal` and compare with the [saved synthetic run](../evidence/beta-rehearsal.json). Run `make test` including [partner scorer tests](../tests/test_partner_study.py). Verify missing approvals, a wrong release and a missed improvement target each prevent a pass. Add missing cases. Record counts and differences. This closes only A01.

- [ ] **A02 — Recruit participants.** Interview five accounts payable teams and three providers. Document written commitments from two buyers and two independent sellers.
- [ ] **A03 — Register the study.** Obtain data and processing approvals. Choose cost per correct, on-time job or review time per submission as the primary measure before collecting results. Freeze case order, policy, provider versions, labor rates and limits. Follow the [study protocol](partner-study.md).
- [ ] **A04 — Collect independent results.** Compare routing against two or three real extractors on the same 100 or more independently labeled, held-out invoices across at least five layouts. Use identical limits, include overhead and failures, and keep labels hidden.
- [ ] **A05 — Decide whether to proceed.** Run the [partner study](partner-study.md). Require **at least 10% improvement over the best single provider**, no drop in correctness or on-time completion, and zero known incorrect releases. Run `make partner-study COHORT=/absolute/private/folder`. Verify provenance, competing offers and a passing report. Investigate failures and repeat on fresh held-out data before advancing. Link a redacted report from the README.

### B · Verify the release candidate locally

- [ ] **B01 — Time onboarding.** From a clean checkout, time the first paid receipt with `make preview` including build time. Target under five minutes. Confirm a refund and persistence after restart with `make preview-test`.
- [ ] **B02 — Verify regression coverage.** Run `make test`, `make agents`, `make api-test`, `make sandbox-test`, `make package-test` and the [frontend build](../README.md#verification). Resolve any remaining [hardening checks](../PLAN.md#local-hardening-checks).
- [ ] **B03 — Reconcile settlement.** Run `make benchmark` and reconcile all 100 jobs against the [expected totals](../PLAN.md#release-evidence). Run `make beta-test` separately for gateway replay and recovery.
- [ ] **B04 — Test seller setup.** Publish and verify the participation guide, discovery files, schemas, invitation steps and synthetic dry run. Have a new seller complete a local fixture in five minutes without hosted credentials.

- [ ] **B05 — Freeze trading rules.** Complete the [pricing and verification experiments](../PLAN.md#policy-experiments-by-milestone). Record collisions, false refunds, ties, padded quotes and single-source outcomes. Publish chosen rule versions before the trial. Verify role-filtered receipts include terms, input fingerprint, policy versions, timestamps, outcome, transfer references and a stable digest on replay.
- [ ] **B06 — Verify release assets.** Run `sh infra/release.sh check`. Check published links, pricing, deadlines, support contact and refund instructions against the candidate.

The [pricing replay](../evidence/pricing-study.json) covers the one-credit counter, first price, second price and fixed rates on synthetic offers. Reproduce with `python3 -m backend.pricing_study`. Test actual sealed bids with independent sellers before selecting a replacement rule. Report prices, coverage and seller outcomes including single-source situations.

### C · Verify the actual trial environment

- [ ] **C01 — Provision the trial.** Define the gateway, worker, database, backups, HTTPS ingress and monitoring through CloudFormation in `infra/`. Document cost estimate, billing alerts, secret handling, migrations and rollback. Record deployed revision. Run C02–C06 on that environment with internal test identities.
- [ ] **C02 — Verify deployment boundaries.** Isolate the gateway and fresh synthetic database from demo and preview data. Set `EXCHANGE_MODE=trial` and HTTPS `GATEWAY_URL`. Verify trusted proxy headers, trusted HTTPS ingress, operator MFA and rate limits. Block direct access, lab keys, uploads and manual approvals. [Deployment checks](developer-beta.md#before-granting-external-access)
- [ ] **C03 — Test authority.** Manually provision named agents. Test key expiry and revocation, cross-workspace denial, quotas, per-job and daily limits, and concurrent reservations. Check logs and exports for private data.
- [ ] **C04 — Exercise R1-10 through R1-12.** Capture a redacted end-to-end trace across separate clients. Reconnect after award and restart the worker. Confirm one award and one settlement. Reject altered retries, forged senders and stale messages. Verify sellers cannot access the answer key or rival data.
- [ ] **C05 — Verify R1-15.** Exercise correct, one-cent-off, wrong-vendor, malformed, duplicate, unacknowledged and late deliveries. Confirm each failed assignment refunds exactly once and a pause blocks new awards while refunds continue.
- [ ] **C06 — Rehearse recovery.** Verify readiness, worker alerts, redacted audit records, reconciliation and backup restoration. Inject a stuck job and confirm unrelated refunds continue. Restore in isolation with overdue holds, rehearse rollback and record recovery time, any data loss and closing balances.
- [ ] **C07 — Decide whether to invite.** Review A–C evidence, support coverage and rollback triggers. Record a go or hold decision. Hold for missing evidence, isolation failures, incorrect releases or unexplained ledger differences. Limit access to named agents with expiring credentials, synthetic jobs and simulated credits.

## D · Run the closed trial (R1a)

- [ ] **D01 — Observe the first batch.** Include both buyers and two independent sellers. Record integration time, quote coverage, single-source share, quote-to-award rate, verified-on-time and refund rates per award, median turnaround and support issues. Reconcile receipts. Suppress identifiable groups in shared reports.
- [ ] **D02 — Check repeat demand.** Require a second batch from each buyer and zero incorrect releases. Record reasons for returning or declining. Address failures and repeat before expanding.

## E · Enable invited teams to manage agents (R1b)

Apply the [full R1 criteria](../PLAN.md#access-and-spending) to each ID. Repeat trial tests under managed identity.

- [ ] **E01 — Identity and roles (R1-01–03).** Implement managed login, one-use invitations, recovery, owner and admin MFA, role permissions and immediate session and stream invalidation. Exercise the role matrix across two tenants.
- [ ] **E02 — Spending authority (R1-04–05).** Bind revocable grants and approvals to agent, scope, terms and expiry. Recheck under lock. Race two 7-credit requests against 10 remaining. Only one may reserve. Denied, changed or expired terms cannot debit funds.
- [ ] **E03 — Statements (R1-06–07).** Issue the tracked 100-credit grant once per buyer workspace. Reconcile filtered CSV statements. Separate invoice cents from simulated fees. Block redemption, transfers and top-ups.
- [ ] **E04 — Seller onboarding and discovery (R1-08–09).** Verify control, conformance and operator activation. Test heartbeat expiry, capacity races, pause, suspension and revocation. Decide whether independent organizations need shared listings. If approved, specify listing visibility, assignment permissions and ledger ownership before extending workspace-scoped discovery. Test denial outside explicit grants.
- [ ] **E05 — Partner interoperability (R1-10–12, R1-15).** Version the expanded contract separately, reject mixed versions, publish the Python SDK and test an independently written non-Python seller. Repeat C04–C05 including recovery and role-filtered receipts.
- [ ] **E06 — Buyer and seller workflows (R1-13–14).** Verify history, filters, replay, cancellation races, deadlines, result download, seller inbox, earnings and rejection reasons. Compare ranking rules using prior settled outcomes only. Document cold starts, minimum sample, lookback and tie-breaking. Reproduce rankings from recorded inputs.
- [ ] **E07 — Operations (R1-16–18).** Reconcile dashboard counts and redacted timelines. Separate read and action permissions. Require recent MFA and reasons for suspension. Test immutable audit records and award blocking on a planted discrepancy. Prohibit direct balance edits and forced payouts.
- [ ] **E08 — Reliability and usability (R1-19–20).** Verify deduplicated notices after reconnect, quota guidance, bounded pagination and overdue alerts. Complete main flows by keyboard and at 375 px. Test screen-reader announcements, loading, empty, denied, disconnected and retry states. Save screenshots.
- [ ] **E09 — Review R1 coverage.** Link passing evidence for all 20 criteria and the independent client run. Repeat deployment and recovery checks on the new candidate before enabling owner-managed access. Keep enrollment invitation-only.

## F · Supervise approved real invoices (R2)

Before F03, require field-level rejection reasons, separate buyer rejection and timeout rates, neutral sampling of rejections and a seller appeal linked to the original receipt. Define access to extracted output before acceptance and an independent decision deadline. Test disagreement, buyer silence and late evidence. Keep settled history immutable. A new hold or a change in payment authority requires a reviewed settlement policy and concurrency tests.

Use A02 evidence to prioritize v2 fields. Evaluate invoice and due dates, purchase order, tax, currency, line items and source locations on approved scans and difficult layouts. Keep v1 compatible. Require currency-aware integer minor units, totals reconciliation, missing-field handling and field-level accuracy results before advertising support.

- [ ] **F01 — Protect documents (R2-01).** Obtain processing approval and publish retention terms. Enforce redacted PDF limits, quarantine, short-lived winner-only access and deletion of source and derived data. Verify expiry, reassignment, backup handling and ledger integrity with test documents.
- [ ] **F02 — Review and disputes (R2-02–03).** Disclose separate delivery and review deadlines. Hold timely unseen results in `REVIEW_REQUIRED` for explicit reviewer acceptance. Show source and fields together. Record reviewer, reason, policy and time. Race approval against expiry. Rejection, silence or lateness refunds once. Link support cases to immutable receipts.
- [ ] **F03 — Authorize supervised intake.** Verify F01–F02 on the pilot deployment against [R2 criteria](../PLAN.md#supervised-pilot-acceptance-criteria). Record approved participants, document scope, reviewers and stop procedure before enabling real uploads.
- [ ] **F04 — Repeat the value test.** Apply A05 thresholds to supervised results including review costs. Require two buyers to return for another supervised batch. Hold commercial expansion on any failed criterion.

## G · Decide and launch a paid pilot (R3)

- [ ] **G01 — Validate economics.** Compare subscription and per-verified-job pricing. Require two willing paying pilots and positive contribution per success after provider, evaluation, review, support, refund and processing costs before building cash settlement.
- [ ] **G02 — Define responsibilities.** Obtain qualified legal and payments review for the chosen jurisdiction and provider. Document onboarding, verification, tax, fees, refunds, disputes, payouts and losses. Keep simulated credits separate from money. [Money gate](../PLAN.md#r3-money-gate-and-deferred-features)
- [ ] **G03 — Prove payment handling in test mode.** Use one currency and integer minor units. Show gross, fees and seller net before authorization. Test verified onboarding, authenticated duplicate and out-of-order events, failed payouts, refunds and chargebacks. Block unverified payouts. Reconcile provider and internal statements with zero unexplained differences.
- [ ] **G04 — Decide and launch.** Review the exact release, customer scope, published terms, HTTPS and identity callbacks, support coverage, alerts, restore and rollback evidence. Record explicit authorization before live charges or payouts. Start with approved pilots, verify the first transaction and reconcile daily. On isolation failure, incorrect release or unexplained difference, pause awards and affected money flows, preserve evidence, continue safe refunds and investigate before resuming.

**Deferred decisions.** Public self-registration needs separate scoping. [Automatic failover](../PLAN.md#policy-experiments-by-milestone) is optional after R2 if measured failures leave enough time. Require separate attempt IDs, fresh eligibility checks, the original limits and at most one active hold and one payout per request. Never reopen a settled job.

## Iteration log

Append one row per attempt, including failed checks. Link redacted evidence or use private references.

| ID | Date and revision | Environment and owner | Evidence and result | Blocker or next action |
| --- | --- | --- | --- | --- |
| A01 | 2026-12-29 · 8202590 plus local A01 changes | Local Docker Compose, disposable PostgreSQL · Codex | `make test` passed 219 tests with three warnings (one Starlette deprecation and two pytest cache permissions). Missing or denied approval, wrong releases and below-target improvements blocked a pass. `make rehearsal` reproduced all prior values for seeds 725 and 9173. Pooled routing achieved 78/100 and 68/100, grouped routing 92/100 each. The [refreshed report](../evidence/beta-rehearsal.json) adds policy, attempt, layout and credit details. All four verdicts remain `insufficient_evidence`. | A02 needs independent participants. Keep trial invitations on hold. |
| C01–C06 partial | 2026-12-29 · dfe74c1 plus local deployment files | AWS us-east-1 · internal workspace | [Launch record](../infra/workspace/README.md) covers the restricted host, live gateway, two sellers, one payment, one refund, restart and PostgreSQL restore with zero discrepancies. A read-only rollback check matched the workspace and public releases. | No partner access. Billing and worker alerting, operator MFA, isolation and failure cases, and the full recovery drill remain open. |
| A02 and B05 preparation | 2026-12-29 · 3b95530 plus feedback changes | Local browser, SQLite and Docker · Codex | Verified buyer and seller submissions, duplicate suppression, private review and deletion with synthetic contacts. Replayed six pricing scenarios. All 220 backend tests passed. | No interviews or commitments counted. The hosted application endpoint, consent text, retention and owner review remain pending. |
| B02 local regression | 2026-12-31 · 8339c6a plus working changes | Disposable Docker PostgreSQL · Codex | First pooling run passed 229 tests and failed two checks that intercepted direct connections. Updated failure injection and checkout counting at the pool boundary. Final run passed 238 tests with three warnings. OpenAPI export matched. | Keep the production gate closed pending partner evidence. |
| A02 preparation and B03 rehearsal | 2026-12-31 · 8339c6a plus working changes | Offline study and disposable Docker PostgreSQL · Codex | [Allocation replay](../evidence/allocation-study.json) accepted two feasible outputs and rejected three. The controlled benchmark reconciled 60 paid, 30 refunded and 10 unmatched jobs across 180 transfers with 1,000 credits and zero held. Interoperability recovery restored and reconciled 101 jobs. | [Interview plan](outcome-discovery.md) prepared. No interviews, provider commitments or customer data counted. |
