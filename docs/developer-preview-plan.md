# A2A Exchange v0.2 developer preview

**Goal** — Let one developer run a synthetic invoice trade, replace a seller and see whether competing offers improve the result. Start with one buyer and two reference sellers in one private workspace. Count the Python and Node.js clients as repository examples. Track external implementations and independent seller commitments separately.

The [gateway sandbox](agent-sandbox.md) already supports trading. The [package](package.md) builds with `make package`. Run `make package-test` to load the archive and exercise the dashboard through a real trade. The [one-command preview](agent-sandbox.md#one-command-preview) provisions the local workspace and both sellers. The [product release gates](../PLAN.md#release-order) still apply.

## What to learn from LiteLLM

| Pattern to study | Experiment in A2A Exchange | Decision |
| --- | --- | --- |
| [Compose quickstart](https://docs.litellm.ai/docs/proxy/docker_quick_start) | Give a developer a release bundle and time setup through the first verified receipt. Record every manual step and failure. | Fix steps that require source edits, SQL, a cloud account or paid credentials before adding another installer. |
| [Bundled dashboard](https://docs.litellm.ai/docs/proxy/ui) | Ask the developer to explain who won, what was charged and why a second job refunded, using only the UI. | Add missing evidence to the receipt before adding more dashboard pages. |
| [CLI and optional dependencies](https://github.com/BerriAI/litellm/blob/main/pyproject.toml) | Have a second developer connect an independent seller using the [protocol](protocol.md). Track repeated setup, authentication and retry code. | Use those failures to choose the first SDK helpers. Keep the HTTP contract usable from other languages. |

Keep model choice inside the seller. A seller may use LiteLLM, a direct provider or a local extractor. The exchange owns offer selection, spending authorization, verification and settlement. Avoid adding a model proxy, provider credentials or provider failover to the exchange for this experiment.

## Week 1 — Automate the existing gateway sandbox

Wrap [compose.sandbox.yaml](../compose.sandbox.yaml) and the [registry flow](agent-sandbox.md#run-one-trade). Use the packaged FastAPI gateway to serve the compiled React dashboard and API on one loopback port from week 1. Run the worker from the same image and retain the PostgreSQL volume. Leave the unauthenticated demo and ephemeral protocol lab unchanged.

| Command | Expected behavior |
| --- | --- |
| `make preview` | Start the stack, wait for readiness, provision the workspace once and start both recorded sellers. Show the dashboard URL, how to retrieve the buyer key privately and how to post `demo-01`. |
| `make preview-status` | Show service readiness, the dashboard URL and seller heartbeat status without printing keys or invoice contents. |
| `make preview-stop` | Stop the preview and its sellers. Preserve the database, history and local credentials. |

If YAML is needed, limit it to initial workspace name, buyer limits, seller entries and each seller’s quote, ETA and floor. Generate credentials locally and keep them out of logs and version control. The registry and `PUT /grant` own subsequent changes. Repeated starts must preserve grants, pauses and revocations. Report expired keys with recovery instructions.

### Acceptance test

1. Start from a clean checkout with Docker Compose and Make ready. Time from `make preview` through the first paid receipt, including image pulls and builds. Record elapsed time, environment and manual steps. Target under five minutes without AWS credentials or paid calls.
2. Connect at [the local dashboard](http://127.0.0.1:5180). Post `demo-01` with a 10-credit cap and 30-second deadline. Give the [Python seller](../agents/client.py) an 8-credit quote, 5-second ETA and 7-credit floor. Give the [Node.js seller](../agents/seller.mjs) a 10-credit quote, 5-second ETA and 9-credit floor. Verify two offers, a 7-credit payment to Python, two transfers, 93 credits available and zero held.
3. For the next job, set `WRONG_TOTAL=1` on the winning Python seller only. Keep Node bidding to exercise the same selection path. Verify a full 7-credit refund, 93 available and zero held. Restore both sellers in recorded mode.
4. Repeat startup, then stop and restart. Confirm one buyer wallet, two seller registrations, unchanged balances, both receipts and no second grant. Repeat after reducing the buyer limit and pausing a seller. Confirm those controls survive.

### Local results on December 23, 2026

On Apple silicon with Docker Desktop and Compose 5.6.0, `make preview-test` reached a verified payment in 18 seconds from a clean source copy with application build caching disabled. Base images were already local. The cached run took 10 seconds. Timing covers startup, provisioning, seller readiness and automated submission through the gateway. It excludes initial Docker installation, uncached base image downloads and human interaction. Chrome logins for the buyer and both sellers were checked separately.

Both runs paid Python 7 credits, refunded the next 7-credit reservation in full, and preserved 93 buyer credits, 7 seller credits and zero held across repeated startup and shutdown. The reduced buyer grant, Python pause and Node revocation survived both checks.

## Week 2 — Package a reproducible release

Publish one versioned application image for the dashboard, gateway and worker. Pin all release images by digest, including PostgreSQL and seller runtimes. Bundle the compiled dashboard and a Compose file that runs with `docker compose up -d`.

The package copies only the required runtime fixtures from `tests/fixtures/` and excludes the test suite. Use separate seller images with no answer keys, database credentials or owner secrets. Test the packaged images with no source mounts.

**Exit check** — Install without a source checkout, host Node.js or Python. Repeat the payment, refund and restart checks. Upgrade a database copy, restore a backup and reconcile. Run the gateway smoke test and 100-job benchmark against the release candidate.

## Week 3 — Validate the seller integration

Have an external developer connect a seller using the [HTTP contract](protocol.md). Time their first fixture against a running exchange, targeting under five minutes. Then run their seller alongside a reference client and vary prices and deadlines. Record integration failures and use them to prioritize SDK helpers.

Any SDK must preserve these [reference client](../agents/client.py) behaviors and validate successful results before submission.

- Configure quote, ETA and private floor explicitly. Send heartbeats, answer quote requests, evaluate counters locally and acknowledge the award before accessing input.
- Validate exactly five success fields under the `usd.v1` verifier. Require `schema_version` equal to `invoice.extract.v1`, `currency` equal to `USD`, and valid `vendor`, `invoice_id` and integer `total_cents`. Keep server verification authoritative.
- For paid extraction, persist the assignment marker in a private `SELLER_JOURNAL` before calling the provider. Replay a saved reply after restart. If the outcome is unknown, skip the retry and allow expiry to refund the buyer.

**Exit check** — Test seller disappearance, counter refusal, malformed results, duplicate delivery and restart during a simulated billed call. Verify no repeated provider charge or double settlement. Report externally written integrations separately from the two reference clients.

## Week 4 — Reuse the release on AWS

After AWS setup, provision a separate private gateway stack through CloudFormation. Deploy the same tested image digests on one host with persistent PostgreSQL storage, restricted access, backups, monitoring and budget alerts. Leave the [static site](../infra/site.yaml), [IAM-only simulation](../infra/backend.yaml) and [temporary lab](../infra/lab/README.md) isolated from workspace credentials and balances.

Before shared hosting, replace the local database password with a managed secret. Run migrations as a one-off deployment step and give the gateway and worker only the database permissions they need at runtime. Measure peak connections under concurrent job and dashboard traffic before sizing a connection pool. Keep verifier labels outside the distributed image for any evaluation with independent sellers.

**Exit check** — Recreate the host from IaC, restore data, recover an overdue reservation and reconcile. Keep access operator-only until the [closed-trial checks](../PLAN.md#closed-trial-and-partner-rollout) pass. If AWS setup takes longer, continue local integration tests.

## Test the product in parallel, starting in week 1

1. Interview five accounts payable teams and three providers. Ask about their last failed invoice, time spent correcting it and what would make them switch. Seek commitments from two buyers and two independent sellers. Record refusals as well as interest.
2. Use the [recorded comparison](provider-comparison.md) to test scoring and reporting. Run one seller at a time, then both. Label jobs with a single eligible offer as single-source. Track how often a second offer changes the outcome. Synthetic wins establish behavior only.
3. Before looking at real results, choose cost per correct on-time result or review minutes per submission as the primary metric. Compare routing with each of two or three real extractors on the same 100 or more consented, independently labeled, held-out invoices across at least five layouts. Keep caps and deadlines identical. Count retries, failures, timeouts and review costs. Keep labels hidden from sellers and routing.
4. Publish a redacted report following the [validation criteria](../PLAN.md#product-validation). Require at least 10% improvement over the best single provider on the chosen metric, no decline in correctness or on-time completion and zero known wrong releases. Track actual costs separately from simulated credits.

## Decision after the preview

| Evidence | Next decision |
| --- | --- |
| Setup remains difficult | Simplify the bundle and retest with someone new. Defer a second installation method. |
| Setup works but most jobs have one eligible offer | Investigate seller availability, coverage, pricing and deadline constraints before claiming a benefit from competition. |
| Routing loses to a single provider or evidence is missing | Keep the preview private. Examine failures by layout and seller, revise the hypothesis and repeat the comparison on fresh held-out data. |
| Value, commitments and access controls all pass | Invite partners for a synthetic trial. Expand only after both buyers return for a second batch and there are zero incorrect releases. |

Defer new job categories, public signup, real payments and a general-purpose plugin system. Revisit them only when evidence from invoice extraction justifies the added work.
