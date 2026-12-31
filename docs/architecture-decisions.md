# Architecture decisions

These decisions separate the running [workspace gateway](agent-sandbox.md), offline experiments and proposed partner features. See the [release plan](../PLAN.md#release-order) for rollout criteria.

---

## 1. Pluggable verification without a static answer key (`#8`)

**Status:** Verifier interface and `invariant` mode implemented in [backend/policies.py](../backend/policies.py) with offline tests in [tests/test_policies.py](../tests/test_policies.py). Existing local jobs continue defaulting to `answer_key` mode.

### Contract

The proposed partner schema records `verifier_mode` and `verifier_version` per job. For the running gateway, read the supported modes and versions from `GET /.well-known/marketplace.json` and the selected version from the receipt.

| Mode | Use case | Inputs | Pass rule |
| --- | --- | --- | --- |
| `answer_key` (default) | Local demo, benchmarks, conformance runs | `expected` (held strictly separate from seller inputs) and `actual` | All required fields match (`verify()` for exact R0, `verify_canonical()` for `canon.v1`). |
| `invariant` | Unseen production invoices without an independent answer key | `actual` only | Structural/arithmetic checks (non-empty `vendor` and `invoice_id`, optional ISO 4217 `currency` and `YYYY-MM-DD` `issue_date`, strict integer `total_cents >= 0`, and optional `sum(line_items.amount_cents) + tax_cents == total_cents`). **Passing invariants alone never releases credits:** every timely unseen submission routes to `REVIEW_REQUIRED` (R2-02) until a designated reviewer explicitly accepts before the review cutoff; rejection, failed invariants, or silence refunds once. |
| `consensus` / human review (R2) | High-value or ambiguous unseen invoices | Independent second submission or reviewer decision | Reserve remains held (`REVIEW_REQUIRED`) until explicit acceptance before review cutoff; rejection or timeout refunds once. Invariants and second opinions only inform the reviewer. |

**Isolation rule:** In `answer_key` mode, expected values are loaded only inside verification after seller delivery. They are never included in `prompts.payload` or seller responses.

**Settlement rule:** All modes return the same list of field check dicts (`{"field", "ok", "reason", ...}`). Any missing check, `ok == False`, or invalid mode fails verification and triggers a single full refund to the buyer.

---

## 2. Negotiation rule and incentive analysis (`#9`)

**Status:** Decision analysis documented below and offline comparison helper implemented in [backend/pricing.py](../backend/pricing.py) with tests in [tests/test_pricing.py](../tests/test_pricing.py). Local R0 keeps `counter = quote - 1` (`counter.v1`) so saved benchmark results and walkthroughs stay reproducible.

### Why `quote - 1` is gameable

Under deterministic `counter = quote - 1`, a rational seller who knows the rule pads its initial quote to `floor + 1` rather than bidding its true reservation price. The single-credit counter produces no genuine price discovery.

### Candidate rules pending offline comparison

| Option | Strategic behavior | Status |
| --- | --- | --- |
| `quote - 1` counter (`counter.v1`, R0) | Sellers pad quotes by +1 credit. Simple to narrate in the 90s demo. | Keep for **R0 local demo only**. |
| Sealed-bid first-price (`first_price.v1`) | Sellers shade bids upward toward expected runner-up, still competitive with multiple sellers. | **Candidate** pending offline comparison. |
| Second-price (Vickrey) with buyer cap (`second_price.v1`) | Truthful bidding is weakly dominant when offers are independent, capped at buyer `budget`. Evaluate only when `>= 2` eligible sellers compete. | **Candidate** pending offline comparison (paired with ledger-derived reliability metadata: `verified_count`, `on_time_rate`, sample size, date window). |
| Fixed rate-card + SLA tier (`rate_card.v1`) | Eliminates bidding latency and matches real document extraction pricing (per page / complexity). | **Candidate** pending offline comparison, including single-source routing when fewer than two eligible sellers exist. |

### Reporting & audit rules

- Never market `budget - price` as "negotiated savings" without an independent single-provider baseline.
- Label jobs with fewer than two eligible offers as **single-source routing**.
- Record every offer, eligibility filter, rejection reason, price rule version, and final award decision as immutable job events.

---

## 3. Canonical field matching (`#10`, version `canon.v1`)

**Status:** Implemented in [backend/policies.py](../backend/policies.py) (`CANONICALIZATION_VERSION = "canon.v1"`, `canonicalize_vendor`, `canonicalize_invoice_id`, `verify_canonical`) with offline tests in [tests/test_policies.py](../tests/test_policies.py).

### Rules (`canon.v1`)

1. **`vendor`** (`canonicalize_vendor`):
   - Unicode NFC-normalize (`unicodedata.normalize("NFC", value)`), lowercase, and trim whitespace.
   - Replace `&` with ` and `, replace punctuation/underscores with spaces (preserving Unicode letters/digits), and collapse repeated whitespace.
   - Iteratively strip trailing legal suffixes: `llc`, `inc`, `ltd`, `corp`, `corporation`, `company`, `co`, `plc`, `lp`, `llp`.
   - Compare canonical strings for equality.
2. **`invoice_id`** (`canonicalize_invoice_id`):
   - Trim whitespace, uppercase, and strip a leading `#`.
   - Normalize internal whitespace, underscores, and repeated hyphens to a single `-`.
   - **Preserve leading zeros and explicit prefixes** so distinct identifiers (e.g., `INV-001` vs. `INV-1`) never silently collide.
3. **`total_cents`**:
   - **Strict integer equality only** (`type(actual) is int and actual == expected`). Booleans, floats, strings, and 1-cent differences always fail and refund.

### Explainable verification record

Each field check in `verify_canonical()` includes:
- `field`, `ok`, `reason` (`exact match`, `canonical match (canon.v1)`, `canonical mismatch (canon.v1)`, `exact integer match`, `integer mismatch`, or `invalid type (expected int)`)
- `raw_expected` / `raw_actual`
- `canonical_expected` / `canonical_actual` (for string fields)
- `rule_version` (`canon.v1` or `strict_int`)

---

## 4. Canonical runtime architecture & consolidation (`#11`)

**Status:** Architecture documented below; shared contract vectors added in [tests/fixtures/contract_vectors.json](../tests/fixtures/contract_vectors.json) and exercised across `backend/policies.py`, `backend/preview.py`, and `frontend/src/browser-demo.ts`.

| Runtime path | Role | Status / plan |
| --- | --- | --- |
| `backend/gateway.py` + `backend/exchange.py` | **Canonical backend execution & settlement path** (PostgreSQL jobs, prompts, reserves, transfers, receipts). | Source of truth for R1+. Simulated sellers run as normal HTTP clients against this gateway. |
| `backend/market.py` | Local synchronous/worker simulator sharing `backend/policies.py`. | Retained for R0 local demo and deterministic benchmark until simulated sellers run fully through `exchange.py`. Do not duplicate matching/verification logic outside `backend/policies.py`. |
| `frontend/src/browser-demo.ts` | Static browser replay/demo when no backend is hosted. | Scoped strictly to static demo UX. Validated against `tests/fixtures/contract_vectors.json` so idempotency, conflict detection, cents parsing, and matching rules cannot drift. |
| `backend/preview.py` + `infra/` | IAM-only AWS Lambda preview with optional DynamoDB receipts. | Thin wrapper over `backend/policies.py` validated against the same shared contract vectors. Not a second marketplace ledger. |

All surfaces must agree on:
- Positive integer budgets/deadlines and integer credit/cent units
- Idempotent replay for identical `request_id` + canonical order inputs
- Conflict error (`409` / `ValueError` / thrown `Error`) when a `request_id` is reused with altered inputs
- Matching, verification, and single-settlement outcomes (`PAID`, `REFUNDED`, `UNMATCHED`)

---

## 5. Public gateway exposure & dynamic external onboarding (`#12`)

**Status:** Design specification for R1a (closed pilot) and R1b (self-serve). Local workspace auth, intake checks, and read-only `GET /.well-known/marketplace.json` discovery metadata are implemented in `backend/gateway.py` and `backend/registry.py`. Public HTTPS exposure remains disabled in `compose.agents.yaml` and `compose.sandbox.yaml` so the lab stays strictly isolated.

### Phased rollout

- **R1a (closed pilot):**
  - Terminate TLS at a managed HTTPS ingress in front of `gateway` (no plaintext public HTTP).
  - Replace static `TOKEN_*` env vars with DB-backed API keys hashed at rest (`sha256` over a 32-byte random secret with a short lookup prefix; raw token shown once at issuance).
  - Replace hardcoded `NAMES` in `backend/exchange.py` with a workspace-scoped `agents` registry table.
  - Enforce per-job credit caps, UTC daily spend grants, per-agent rate limits (`429`), and a global award kill switch that never pauses refunds.
- **R1b (self-serve):**
  - Public registration draft flow (`draft` → `testing` → `active` / `paused` / `suspended` / `revoked`).
  - Automated conformance runner executed before any new seller receives live `quote.request` prompts.
  - Self-serve key rotation (immediate invalidation of old key) and revocation (immediate `401`).

### Proposed R1 database schema

```sql
CREATE TABLE workspaces (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    daily_credit_cap integer NOT NULL CHECK (daily_credit_cap >= 0),
    suspended_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agents (
    id text PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces,
    role text NOT NULL CHECK (role IN ('buyer', 'seller')),
    display_name text NOT NULL,
    skill_id text NOT NULL,
    service_version text NOT NULL,
    concurrency_limit integer NOT NULL CHECK (concurrency_limit > 0),
    status text NOT NULL CHECK (status IN ('draft', 'testing', 'active', 'paused', 'suspended', 'revoked')),
    last_heartbeat_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE agent_keys (
    id uuid PRIMARY KEY,
    agent_id text NOT NULL REFERENCES agents,
    key_prefix text NOT NULL,
    secret_hash bytea NOT NULL,
    scopes text[] NOT NULL,
    expires_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (key_prefix)
);
CREATE INDEX active_agent_keys ON agent_keys (agent_id) WHERE revoked_at IS NULL;
```

### Auth & scoping rules

- Lookup key by `key_prefix`, verify constant-time `compare_digest(sha256(token), secret_hash)`, reject expired or revoked keys with `401`, and reject suspended agents with `403`.
- Never store plaintext bearer tokens in PostgreSQL, logs, or audit events.
- Scope every inbox read (`GET /agents/{id}/messages`), reply (`POST /jobs/{id}/messages`), task poll (`GET /tasks/{id}`), and receipt read (`GET /jobs/{id}/receipt`) to the authenticated `agent_id` and its `workspace_id` (wrong agent inbox → `403`, cross-workspace or unassigned job → `404`).

### Seller conformance gate (required before `active`)

Before receiving live `quote.request` prompts, a candidate seller in `testing` status must pass automated sandbox jobs verifying:
1. Valid `offer`, `decision`, `ack`, and `delivery` lifecycle completing to `PAID`.
2. Duplicate reply with identical `prompt_id` + payload returns the same acknowledgement; altered payload returns `409`.
3. Invalid/malformed delivery payload is rejected without payout and triggers a full refund.
4. Missed `ack` or `delivery` deadline results in a single full refund and late replies return `409`.
5. No access to rival inboxes, answer keys, or unassigned job documents.

## 6. Managed operator access and platform monitoring

**Implemented in the gateway and console.** The [trial runbook](../infra/workspace/COGNITO.md) covers provisioning and deployment checks. Partner rollout remains subject to [release criteria](release-checklist.md).

Cognito handles interactive sign-in and authenticator enrollment. The gateway binds a managed session to an exchange principal and checks its role. This keeps identity verification separate from platform authority. Operators can act across workspaces. Owners remain scoped to their workspace. Agent clients keep their own scoped credentials.

The [operator overview](protocol.md#operator-api) reads a consistent database snapshot so balances, holds and counts agree during settlement. It returns all-time totals and at most 100 recent jobs to bound the job payload. This limits historical searches. Invoice data, bids and credentials stay outside the overview. Busy sellers remain distinguishable from offline sellers so a full queue does not imply an outage.

Global award pause preserves existing reservations. Workspace suspension refunds reserved work immediately to avoid stranded holds. Restoration cannot reverse refunds. The console explains these distinct effects before confirmation and the gateway records a reason for each change. If confirmation fails, inspect current state and the audit log before repeating a write.

### Workspace settlement concurrency and credential lifecycle

Counter acceptance enters the shared workspace gate before locking the job, matching the order used by suspension. The award check retains its gate for other callers. Job locks still precede account locks. This prevents a lock-order inversion without relying on which job states suspension selects.

Registry CLI and API rotations use the same 24-hour policy to avoid divergent authority after replacement. Explicit rotation reauthorizes the principal while preserving pauses. Local preview renewal remains a separate seven-day operation that refuses revoked credentials.

### Gateway connections

Each gateway process creates a Psycopg pool on startup and closes it on shutdown. Request dependencies borrow one checked connection per transaction and commit or roll back before reuse. Allow up to ten connections per process with a two-second checkout timeout. Plan database capacity separately for direct connections from workers, uploads, managed login and maintenance. These keep their existing transaction boundaries. Mounted ASGI deployments must run `gateway_lifespan` on the parent app.

### Seller outcomes and Operations visibility (#95–#97)

Routing and the Agents panel use one rule for eligible samples. An explicit rejection evaluates a delivery and counts as a refund. Review expiry and operator suspension do not establish seller performance. Probes are diagnostics. Exclude all three from both measures. The panel covers the last 24 hours across layouts. Routing uses prior buyer and skill history with optional layout filtering and retains the existing scoring formula. This changes future selections and recomputed metrics without rewriting recorded scores, settlement events or balances. Every refund remains in the ledger.

Keep existing auditor access to workspace performance, transfers and negotiation history so auditors can verify outcomes. Reserve private review material and decisions for owners. The [role table](protocol.md#workspace-monitoring-extensions) corrects the earlier owner-only description. No endpoint, wire format or access grant changes.

### Preview and release checks (#91–#94)

Use the same fixture layout for lab installs and local release packages so the gateway can load verifier data without including it in seller distributions. The homepage simulation derives values from the invoice in the browser. Its example illustrates settlement rules and cannot demonstrate verifier isolation.

The trial monitors named services and reuses the rollout credential check to avoid alerts for deliberately stopped reference sellers. The check reads existing credentials without provisioning or renewing them.

An optional progress request must never delay delivery beyond its reporting budget. The Node reference client races a 500 ms timer against the response and aborts outstanding work on timeout. Agent CI uses Node 22 to match the reference container. The regression test times stalled progress separately from interpreter startup and reports sanitized failure diagnostics.

## 7. Reporting and quality checks for PR #90

The dashboard keeps the newest 50 audit events until a reader expands history. Once expanded, a visible refresh follows at most three server pages. Beyond that limit, show the newest contiguous window and offer its cursor for manual paging. This bounds poll traffic without presenting a gap as continuous history ([#98](https://github.com/tbiraj8/a2aexchange/issues/98)). The audit component owns this state independently of other operations requests.

An operator can end an assignment before the seller has had the allotted time to respond. Exclude that unanswered sample from acknowledgement reliability using the settlement time and suspension reason ([#99](https://github.com/tbiraj8/a2aexchange/issues/99)). Keep completed observations and misses already due. Settlement, refunds and accounting rules remain unchanged.

Operator routes share the gateway authentication dependencies in a separate module to keep authorization consistent. The public API is unchanged. The worker tracks job retries separately from upload cleanup so a failing item can back off independently. Idle waits end at the earliest pending job retry, cleanup or polling deadline.

The [locked environments](../CONTRIBUTING.md#locked-python-environments) keep release jobs independent of development tools and make transitive updates reviewable. Static checks run on every revision. The complexity baseline at `096f151` allows incremental refactoring of existing protocol, lifecycle and study functions while blocking new violations. The worker loop was split up and needs no exception.

## 8. Shared rules for verification, accounting and dashboards

Intake and reservation share the UTC spending calculation and the reconciliation audit record. Intake checks whether capacity remains and commits a blocked attempt before returning an error. Reservation checks the actual price against remaining capacity and keeps the audit record in the worker transaction. Those decisions stay with each caller to preserve lock order and rollback behavior.

Canonical verification builds one result per field. Vendor suffix conflicts, invoice ID normalization and integer checks keep their own rules. Both audit views use the same event projection and cursor logic. Workspace routes derive scope from the authorized principal. The platform route checks operator access before accepting an optional workspace filter. Dashboard reads that require a consistent snapshot start it before looking up the principal.

Dashboard actions share busy, error and sign-out handling to keep access failures consistent. CI, deployment and budget workflows share the locked Python setup action so a change to hash verification applies to every caller. Docker builds remain self-contained.

## 9. Managed administrator sessions

Owners and operators need to monitor the exchange for longer than a single MFA window. The gateway therefore issues an opaque local session with a sliding 30-minute activity deadline and a fixed eight-hour limit from verified Cognito authentication. This replaces the five-minute administrative session limit. The [trial policy](../infra/workspace/COGNITO.md#browser-session-policy) leaves buyer and machine credentials unchanged.

Renewal requires the browser cookie, matching bearer and workspace origin. Monitoring requests never renew access. The gateway rechecks local grants on every request and restricts administrative writes to the first five minutes after MFA. This decision keeps long-lived access read-only after the freshness window. A new sign-in rotates the session and requires explicit resubmission. No provider refresh token or pending action is stored. Disabling a Cognito user alone does not immediately revoke the local session, so incident response must also revoke the exchange grant.

## 10. Gateway connections and verification inputs

Browser authentication and document uploads share the gateway pool so slow clients cannot open an independent set of connections. Release the connection while receiving and parsing the document, then recheck credentials before saving. Count valid session requests against the same principal limit as API calls, including denied stale writes. Recognized sessions keep their own accounting on renewal failure. Unknown cookies map to 4,096 buckets by hashed client address to bound storage without a single global limit. Clients behind the same proxy or with a hash collision can share that limit. Logout has independent limits so API traffic cannot exhaust sign-out capacity. The reverse proxy limits traffic per source before requests reach the pool.

The operator keeps the matching synthetic key file separate from the release archive. The gateway validates it at startup and checks for drift on readiness probes to avoid taking work with a missing or mismatched key. A timeout has no submission, so workers can refund expired reservations without opening a key file. Only the simulator needs recorded responses. The manifest covers both archive and key to detect mismatched releases. Credential rotation also records the locked role, pause and revocation state before and after the change so operators can distinguish reactivation from routine replacement.
