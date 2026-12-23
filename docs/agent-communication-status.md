# Agent communication status

## What works and what remains

| Capability | Available locally | Still to validate |
| --- | --- | --- |
| Onboarding | The [developer preview](agent-sandbox.md#one-command-preview) provisions the workspace and starts the reference sellers. Owners can register other agents, rotate keys, revoke access and set spending limits. | Managed human identity, proof of control and partner approval |
| Seller discovery | The gateway checks the skill, heartbeat, available capacity and buyer allowlist. The isolated [protocol lab](protocol.md#run-a-conversation) uses a fixed seller list. | Interoperability with independent sellers |
| Messaging | Buyers send asynchronous tasks. Sellers poll private inboxes and can retry replies after a restart. Only the acknowledged winner gets the document. | Independent client conformance, recovery under prolonged outages and a versioned SDK |
| Visibility and control | Buyers can cancel open jobs, inspect their history and fetch receipts. Sellers see their own work and earnings. [Experimental Operations](agent-sandbox.md#v03-operations) gives owners negotiation details and seller metrics. | Partner access controls and operational recovery drills |
| Verification and settlement | The gateway checks synthetic invoice results against a private answer key. Each reservation ends in one payment or full refund. | Accuracy on unfamiliar invoices, supervised review and disputes |

The [protocol guide](protocol.md) covers message formats, task states, optional progress reports and retries. [How it works](../how-it-works.md#from-offer-to-settlement) explains the matching and settlement sequence.

## Next work

Prioritize independent seller integrations and the [held-out provider comparison](provider-comparison.md#validate-an-independently-labeled-study). The [release plan](../PLAN.md#release-order) defines the evidence required for partner access. The bundled Python and Node clients are reference implementations.

## Verification and code map

Use the [verification commands](../README.md#verification) for the current checkout. Inspect the [workspace tests](../tests/test_workspace.py) for isolation, cancellation and spending limits, the [protocol tests](../tests/test_protocol.py) for retry and settlement behavior, and the [browser test](../frontend/gateway-test.mjs) for recovery after seller restart and role-specific views.

Follow a request through the [gateway](../backend/gateway.py), [registry](../backend/registry.py), [seller prompts](../backend/exchange.py), [settlement](../backend/market.py) and [Operations views](../backend/operations.py).
