# Repository Guidelines

## Project Structure

Read [PLAN.md](PLAN.md) for the matching rules, settlement contract, and release criteria.

- `backend/` — FastAPI routes, worker, shared Python policies, verification, and settlement.
- `backend/migrations/` — PostgreSQL schema changes and constraints.
- `frontend/` — React, TypeScript and Vite with separate [demo and gateway modes](frontend/README.md#dashboard-modes).
- `preview/` — Local workspace provisioning, credential management and restart checks.
- `infra/` — Provision hosting resources only through CloudFormation. Keep credentials out of templates and browser builds.
- `tests/` — Pytest unit and integration suites. Keep synthetic invoices, recorded responses, and separate answer keys in `tests/fixtures/`. Never pass answer keys to sellers.

## Documentation and contract rule

Every addition, modification, deprecation or removal of a feature, endpoint, API contract, workflow, configuration, permission or design decision must update the affected documentation and specifications in the same change. Follow the [change checklist](CONTRIBUTING.md#documentation-and-contracts) before staging. Record decisions and their rationale even when no code changes. For API changes, update FastAPI models, regenerate the checked-in OpenAPI file and verify it against the exporter. Include the docs changed and checks run in the handoff. If a purely internal change affects no documented behavior or decision, explain why.

## Local Development

Run from the repository root with Docker Compose.

| Command | Purpose |
| --- | --- |
| `docker compose up --build` | Start React, FastAPI, the worker and PostgreSQL. |
| `make preview` | Start the authenticated local workspace and recorded sellers. |
| `make test` | Run backend tests against disposable PostgreSQL. |
| `make reset` | Clear and reseed only the local demo database. |
| `make benchmark` | Run 100 jobs with ten concurrent workers against a disposable database. |
| `make agents` | Run the isolated buyer and seller protocol lab. |
| `sh infra/release.sh check` | Build public assets and run site checks including cfn-lint. |

See [verification commands](README.md#verification) for the preview, sandbox and package tests. Use recorded responses by default so local runs require no paid API keys.

## Coding Style and Naming

Use four spaces and `snake_case` for Python functions and modules. Use two spaces in TypeScript, `camelCase` for variables, and `PascalCase` for React components. Run `npm run format` in `frontend/` for Prettier.

Represent credits and invoice cents as separate integers. Lock the job before account rows and commit each balance change with its ledger transfer and job event.

## Testing Guidelines

Name Pytest files `test_*.py` and tests after observable outcomes, such as `test_wrong_total_refunds_full_reserve`. Cover tied quotes, expired offers, insufficient budgets, and late deliveries. Use independent PostgreSQL connections to race settlement attempts. Assert that balances stay nonnegative, each job settles at most once, and total credits including reserves remain constant.

## Commits and Pull Requests

Keep related work on one existing working branch across the session. Stage only the requested changes and leave commits to the owner. Do not commit or push. Ask for explicit permission before creating any branch or opening any pull request.

If authorized to create a branch, branch from `main` using `feature/`, `fix/`, `docs/`, or `chore/`. If authorized to open a PR, target `main`. Never bypass checks or push directly to `main`. Leave manual approval and merging to the repository owner.

Use short, imperative subjects such as `Reject expired offers before reservation`. Describe the behavior change, link relevant issues, and list tests run. Include screenshots for dashboard changes and reconciliation results for settlement changes.

See [pull request reviews](docs/merge-approval.md) for the rules on `main`. Never use the owner review exception or approve a workflow on behalf of a reviewer.
