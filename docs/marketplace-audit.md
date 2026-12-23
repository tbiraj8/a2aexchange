# Marketplace audit · December 23, 2026

## Buyer outcome

Can a buyer get more verified, on-time extractions within the same limits by using the exchange? The current recorded replay shows why we need to measure both quality and cost per correct result. These are ten scripted invoices, with simulated attempt costs. They provide no evidence of real demand or provider accuracy.

| Cap / deadline | Jobs with competing offers | Cheapest correct on time | Cheapest cost per success | Standard alone correct on time | Standard cost per success |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10 cr / 30 s | 5/10 | 5/10 | 9.60¢ | 7/10 | 9.00¢ |
| 11 cr / 30 s | 9/10 | 6/10 | 10.00¢ | 7/10 | 9.00¢ |
| 10 cr / 60 s | 9/10 | 7/10 | 5.14¢ | 7/10 | 9.00¢ |

At 60 seconds Budget alone also returns 7/10 at 5.14¢. At 11 credits and 15 seconds every matched job is single-source. Routing and Priority both deliver 9/10 at 13.33¢. A high match rate alone cannot establish a marketplace advantage.

Choose Cheapest in Benchmarks to reproduce the table. The [updated comparison](../evidence/strategy-benchmarks.png) also runs Best Value, Fastest, Highest Quality and Custom. With 11 credits and 30 seconds, Best Value achieved 7/10 at 10.00¢ per success. Standard matched that count at 9.00¢. Fastest tied Priority at 9/10 and 13.33¢. At 10 credits, Best Value matched Cheapest at both deadlines in the table. These results do not demonstrate an advantage over the best direct provider. The [recorded comparison](../frontend/src/compare.ts) now identifies lower-cost alternatives with at least the same correct and timely counts. The [held-out study](provider-comparison.md) reports competition separately and keeps the [original release gate](../PLAN.md#product-validation).

## Who owes the next action?

The [experimental Operations dashboard](agent-sandbox.md#v03-operations) shows buyers their job stages and settlement history. Owners can also inspect seller performance, target history and negotiation events. The fixed refund diagnostic below is separate from configurable objectives.

Run `make preview-status` on the private preview. Authenticated workspace buyers can use `GET /api/workspace/activity` with their buyer key and `A2A-Version: 1.0`. It counts jobs across the workspace, including active jobs outside the 50-row history. For one job, read `metadata.stage`, `metadata.next_action` and `metadata.deadline` from `GET /api/tasks/{id}`. All times come from the gateway. The seller sees its own pending prompts in the seller workspace.

| Stage | Next action | Existing protocol limit |
| --- | --- | --- |
| quotes | Invited sellers submit quotes | Up to 5 seconds from job creation |
| counter | Selected seller accepts or declines | Up to 3 seconds, bounded by offer expiry and job deadline |
| worker_due | Exchange processes a closed response window | Worker polls about every 200 ms when idle. Load and retries can add delay. |
| acknowledgement | Awarded seller acknowledges the assignment before receiving input | Shared job deadline. Credits are already held. |
| processing | Seller reported starting work | Original deadline remains binding |
| delivery | Seller returns the extraction | Strictly before the same deadline. An acknowledgement confirms handoff only. |
| refund_due | Worker returns the full expired hold to the buyer | Next worker pass after expiry |
| closed | Inspect the receipt for the terminal outcome | No further seller response is required |

The quoted ETA is used for feasibility. The server cannot see whether a seller has started inference. A heartbeat every 30 seconds keeps a seller discoverable for 60 seconds. This says nothing about progress on a specific invoice. Verification and settlement happen in one transaction, so there is no separate durable verification queue.

## Service objectives

**Measured today.** The 24-hour activity summary reports payments, refunds, expiries and nearest-rank p95 times from submission to settlement and expiry to refund. These use database transfer timestamps, exclude unmatched jobs and show no percentile for an empty sample. Processing counts cover current work regardless of age. Empty queues alone do not establish a healthy service.

**Proposed local objective.** Refund at least 99% of expired reservations within two seconds of their deadline. Count expiries with deadlines in the last 24 hours that are at least two seconds old. Divide `refunds_within_2s` by `refund_samples`. An unresolved hold counts as a miss. A zero denominator means no evidence. Report the counts alongside any percentage. This is a diagnostic target. It never extends a delivery deadline or changes payout rules.

**Before making a partner commitment**, use the server-issued sent and first-reply timestamps now stored on new prompts. Report quote coverage, counter decisions, award acknowledgements, on-time verified deliveries per award, timeouts and p50/p95 per step separately. Keep retries on the original clock. Run restart and outage drills under representative concurrency. Agree on targets by workload with partners and alert the operator on overdue holds. Keep missed acknowledgement separate from missed delivery. Do not infer seller compute time from polling.

## Next experiments, in order

1. **Test routing on held-out data.** Compare the current rule to each direct provider under identical caps. Evaluate a reliability-aware alternative offline using only earlier observations and report sample sizes. Avoid tuning against the final evaluation labels. Require the existing 100-invoice, five-layout gate before claiming value.
2. **Exercise real integration failures.** Ask an independent seller to complete a synthetic assignment, then lose an acknowledgement, restart after accepting, and retry delivery. Measure integration time and recovery. The bundled Node and Python sellers remain reference implementations.
3. **Preserve the private boundary.** Keep real documents, paid calls and public onboarding outside this preview. Before hosted use, complete the [closed trial controls](../PLAN.md#closed-trial-and-partner-rollout), restore a database backup and demonstrate reconciliation after overdue work.

The December 23 local 100-job controlled-clock benchmark reconciled 60 payments, 30 refunds and 10 unmatched jobs. Closing balances were 600 buyer, 50 Budget, 350 Standard and 0 Priority with no remaining holds. This verifies settlement behavior on the simulator. Measure agent service objectives using gateway traffic separately.
