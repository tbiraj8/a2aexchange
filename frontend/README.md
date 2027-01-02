# React dashboard contract

The UI is a separate React + TypeScript project. Use Vite for the
browser build and keep its package manifest, lockfile and component tests
inside this directory. Run `npm ci && npm run dev` here with the demo API running and the Compose UI stopped.

## Dashboard modes

| Mode | Entry point | Data source |
| --- | --- | --- |
| Local demo | `npm run dev` | Shared FastAPI demo via the [Vite proxy](vite.config.ts) |
| Workspace | `make preview` from the repository root | Authenticated gateway and PostgreSQL. Follow the [Buyer quickstart](../docs/agent-sandbox.md#one-command-preview). |
| Hosted demo | `npm run build:hosted` | Recorded fixtures and tab-local state |

The [package build](../Dockerfile) selects gateway mode. [Gateway](src/Gateway.tsx) connects a single role per tab. [Operations](src/Operations.tsx) polls the gateway and renders the permitted views. The server enforces [role boundaries](../docs/protocol.md#workspace-monitoring-extensions). Auditor credentials are API-only. The owner audit view pauses polling in hidden tabs and keeps failed page requests visible until retry succeeds or no older page remains. After a burst of more than three pages, use **Load older events** to continue from the last displayed row. Run `make sandbox-test` from the repository root to exercise the workspace in Chrome.

## Managed workspace

The hosted homepage prototype links the buyer and three sellers in a diagram. Choose **Correct**, **1¢ off** or **Late** there or in the invoice example. Both views show the same simulated settlement and switching scenarios never submits a job. **Try a transaction** jumps to the detailed invoice. **Run locally** lets you copy `make preview` for a checkout with Docker Compose and Make. See the [desktop](../evidence/home-1280.png) and [mobile](../evidence/home-390.png) layouts.

The hosted header and browser demo link to [the private workspace](https://app.a2aexchange.net/). The sign-in button stays outside the collapsed menu on small screens. The homepage footer also links to the workspace. See [desktop](../evidence/workspace-link-desktop.png) and [mobile](../evidence/workspace-link-mobile.png) examples. These links navigate to the managed login page. They do not grant network access or pass credentials. The workspace still requires an approved network and an invitation.

[ManagedLogin](src/ManagedLogin.tsx) offers Cognito sign-in and [account help](../evidence/cognito-help.png). A browser profile shares its managed session across tabs. Use separate profiles for simultaneous roles. Owners and buyers use Operations. The [operator console](src/Operator.tsx) uses the [operator API](../docs/protocol.md#operator-api).

Managed owners and operators can stay signed in for up to eight hours with a 30-minute inactivity timeout. The browser warns two minutes before expiry. Only visible user interactions renew the idle deadline. After five minutes a banner offers a fresh MFA sign-in before changes. Save edits elsewhere first. The server still challenges stale writes and requires manual resubmission. Buyers keep their five-minute limit. See [browser session policy](../infra/workspace/COGNITO.md#browser-session-policy).

The operator console refreshes visible monitoring views every 15 seconds by default and pauses polling during confirmations and ledger inspection. Audit history refreshes manually. Use Retry after a failed overview refresh. Changes stay disabled until the overview loads successfully. Search and filters operate on loaded records.

From `frontend/`, run `npm run build -- --mode gateway && node cognito-test.mjs` with Chrome installed. This checks simulated sign-in, navigation, keyboard focus, controls, error recovery and responsive layouts. It does not exercise a live identity provider.

## Local demo request flow

1. Fetch `GET /invoices` and the consistent `GET /snapshot` view on page load.
   The invoice selector uses a fixture key such as `demo-01`. The printed
   invoice number belongs to the document being extracted.
2. Generate a request ID with `crypto.randomUUID()` per submission. Send
   `POST /jobs` using the [example body](../README.md). Disable the submit
   button while pending. Reuse the ID and body if the connection drops.
3. Render the returned job. Use its server-generated ID for
   `GET /jobs/{id}`. A failed request preserves its retry ID until the inputs change.
4. Subscribe to
   `GET /jobs/{id}/events` with EventSource. Refresh job and balance snapshots
   after changes and on reconnect. Close subscriptions when switching jobs.
   Never calculate settlement or move credits in the browser.

## Independent deployment

Keep HTTP calls in the shared API helper. Use a relative `/api` prefix.
The [development proxy](vite.config.ts) strips that prefix before forwarding to the demo API. The packaged gateway serves its API under the prefix directly.

The [static hosting build](../infra/README.md) uses an in-memory simulation and no API. A future authenticated AWS layout could use Route 53 to resolve the app hostname to CloudFront.
In that future layout CloudFront would serve the static React build and send
`/api/*` to a separate API origin with caching disabled. Strip the prefix
before forwarding. Allow POST and preserve streaming responses. Only backend
services connect to PostgreSQL.

## Future project boundaries

| Project | Owns |
| --- | --- |
| UI | React, browser tests, static build |
| Backend | FastAPI, worker, policies, settlement, OpenAPI contract |
| Database | Versioned migrations, seed tooling and migration tests |
| Infrastructure | Network, database provisioning, service hosting, CDN and DNS |

Split repositories when each project has a repeatable build and independent
release process. Move migration execution out of API startup before splitting
the database project. Apply backward-compatible schema changes before deploying
dependent services. Keep Route 53 in infrastructure unless DNS needs a separate
owner or deployment lifecycle.
