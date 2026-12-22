# AgentExchange · Release plan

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

## Proposed rules to freeze in week 1

| Seller ID | Strategy | Quote | Estimated delivery | Private floor |
| --- | --- | ---: | ---: | ---: |
| S01 | Budget | 6 | 45 s | 5 |
| S02 | Standard | 8 | 20 s | 7 |
| S03 | Priority | 11 | 8 s | 10 |

Only the seller knows its floor during negotiation. A demo explanation can reveal it after the decision. The buyer sees quote, seller ID, estimated delivery and offer expiry.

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
- **Storage** — Jobs store state, deadlines, selected offer and agreed price. Offers store a unique job/seller pair and one counter decision. Keep deliveries, ordered job events, accounts and immutable transfers. Record state changes and their events in the same transaction.

### Settlement contract

OPEN → RESERVED → PAID or REFUNDED. OPEN can also end UNMATCHED or UNFUNDED. Record negotiation steps as events. A replay creates a new job ID.

- Lock the job first, then affected accounts in stable ID order. Require the expected state. Check time after acquiring locks. Reserve the accepted amount from buyer to a job-specific reserve using a guarded debit.
- From RESERVED, move the entire reserve to the selected seller on timely verification or back to the buyer on failure or expiry. Commit balances, transfer, terminal state and event together. Reject a second terminal transition with a conflict and no ledger change.
- Use one transfer row with source, destination and positive integer amount. Enforce unique (job_id, phase) with phases RESERVE and SETTLE shared by both settlement outcomes. Enforce nonnegative account balances. Reconcile balances by replaying transfers from the seed.

## Five weeks · 55 hours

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

**Expected results, pending execution** — 90 reservations, 60 payments, 30 full refunds, 10 unmatched, 180 transfers. Closing balances should be buyer 600, Budget 50, Standard 350, Priority 0 and reserves 0.

- Fail the run on a negative balance, duplicate payout, unbalanced transfer history, nonzero terminal reserve, incorrect recipient or amount, missing refund, unfinished job or change in total credits. Check committed snapshots and reconcile every job.
- Separately race two payouts, payout against expiry, and two reservations against a buyer with only 7 credits. Use independent database connections. Test duplicate submission, worker restart, wrong vendor, wrong ID, invalid types and exact deadline boundaries.
- Report match rate as reserved jobs divided by submitted jobs, including later refunds as matches. Report payment and refund counts separately. Measure median elapsed time from submission to committed reservation for matched jobs using real timestamps. Document worker count, clock mode, seed, hardware and commit. Keep simulated timing separate from live timing.
- Planned commands are `docker compose up --build`, `make reset` for the local demo database, `make test` and `make benchmark`. Save raw results and a readable summary with the demo recordings. These commands are implementation targets.

**First coding session** — Bring up PostgreSQL and FastAPI, migrate the job and account tables, seed one invoice and the demo balances, then post and retrieve one OPEN job. Expand to the remaining fixtures once that path works.
