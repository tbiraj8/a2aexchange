# Which agent outcomes can a buyer verify?

Use this guide before adding another hosted task type. The [release checklist](release-checklist.md) tracks actual evidence. A signup, a compliment and an interview are different signals.

## Interview plan

Speak with 15 distinct buyer teams. Include ten AI platform, engineering or FinOps leads and five accounts payable teams with responsibility for extraction or document workflows. Interview three independent providers separately. Only qualifying accounts payable and provider interviews count toward A02. Keep the requirement for written evaluation commitments from two buyers and two independent sellers.

Spend the first 15 minutes on a recent incident. Save the demo for the last five minutes.

1. Walk me through the last outsourced agent result your team rejected. What happened next?
2. Who detected the problem, and how long did that take? What did the failed call, retries and review cost?
3. What evidence would have let someone else make the same decision? Could a program check it before acceptance? Which mistakes would still pass?
4. Who paid for the failed work? Who could stop further spending? What did your current tools already handle?
5. If you could change one step, which would it be? What would you keep exactly as it is?

Ask providers which checks they would accept, how they would challenge a rejection and who would cover retries. Ask buyers who owns the budget, what approval a trial requires and whether they will schedule a second session to agree on a measurable test. Ask permission before retaining notes. Keep raw materials out of the repository and use anonymous identifiers in aggregate reports.

Record one row per team in a private location. Leave unknown numbers blank.

| Team ID | Role | Latest failure | Frequency | Cost per failure | Review minutes | Existing control | Missing check | Next action and date |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

## Decision after the interviews

Count recurring incidents with a named owner and a measurable consequence. Record disconfirming cases, including buyers who already have an adequate tool.

- If two teams can define the same acceptance test and commit to evaluating it, scope a supervised pilot. Agree on dispute handling and a baseline first. Discuss a 90-day support engagement separately from any movement of money through the exchange.
- If spend controls dominate, compare the missing control with the buyer’s current gateway. Identify the actual rate data needed before proposing metering.
- If routing dominates, follow the [held-out study](partner-study.md) with approved data, real provider costs and timed review. Compare against the strongest single provider.
- If no repeated problem leads to a commitment, maintain the open-source reference implementation and pause commercial expansion.

## Offline allocation experiment

Run from the repository root with Python 3.11 or later.

```sh
python3 -m backend.allocation_study
python3 -m backend.allocation_study | cmp - evidence/allocation-study.json
```

The [fixture](../tests/fixtures/allocation.json) contains synthetic USD payments, invoices and proposed groupings. The buyer supplies trusted source records with unique identifiers in each list, an account and positive integer cents. The proposed output maps each payment ID to a nonempty list of invoice IDs.

The [verifier](../backend/allocation_study.py) indexes the source once, then checks every invoice belongs to the payment account, appears exactly once and contributes to the correct payment subtotal. Every payment and invoice must be covered. It rejects invalid source records before grading a proposal. It uses no precomputed allocation.

For account A, one payment can cover the 299-cent and 401-cent invoices while another covers a 700-cent invoice. Swapping those groups is equally valid. Account B’s 700-cent invoice cannot be substituted. A matching grand total alone would miss that error.

This verifies feasibility only. It cannot prove payer intent, source authenticity, optimality or real-world correctness. If the payer designated a particular invoice, the acceptance rule would need that evidence. The study runs locally with no seller calls, gateway registration, settlement or economic claim.
