# Contributing to A2A Exchange

Start with the [preview](docs/agent-sandbox.md#one-command-preview) and [acceptance criteria](PLAN.md). Discuss changes to trading rules, financial semantics or public inputs in an issue before implementing them. Use [private reporting](SECURITY.md) for security concerns.

## First change

1. Reproduce the behavior with a synthetic example. Keep invoice inputs, recorded responses and private answer keys separate. Never include real contact details, invoices, logs with credentials or live API keys.
2. Use four spaces and snake_case in Python. Use two spaces, camelCase and PascalCase components in TypeScript. Keep service credits and invoice amounts separate.
3. Add an outcome-based regression test. For settlement, race independent database connections and check balances, one settlement and conservation of credits. For an application form change, test explicit consent, retries and private review.
4. Run the relevant [verification commands](README.md#verification). Website changes need the hosted browser checks. For research intake, follow the [pilot runbook](infra/pilot/README.md).

## Documentation and contracts

Update the affected documents and specifications in the same change as the behavior. Apply this to additions, changes, deprecations and removals, including decisions made without code changes.

| Change | Required updates |
| --- | --- |
| Feature or user workflow | Update the relevant README, quickstart or user guide, examples and tests. Replace outdated screenshots with synthetic evidence. |
| Endpoint, event or wire format | Update FastAPI request and response models, authorization, status codes, errors and examples. Update [protocol docs](docs/protocol.md), clients and contract tests. Explain compatibility and migration for changed or removed fields. |
| Architecture, product or policy decision | Record scope, status, rationale, consequences and superseded decisions in [architecture decisions](docs/architecture-decisions.md) or [PLAN.md](PLAN.md). Revisit acceptance and release criteria. |
| Configuration, access, deployment or recovery | Update the affected runbook, infrastructure definitions, prerequisites, validation and rollback or teardown instructions. Keep credentials out of examples. |

For gateway API changes, run these commands from the repository root. Generate the file from FastAPI in the pinned image. The hosted reference and download both use this file. Keep the exporter's compact formatting because CI compares the files byte for byte. Prettier ignores the snapshot when run from the repository root or `frontend/`.

```sh
sh infra/export-api.sh > frontend/gateway-openapi.json.tmp &&
  mv frontend/gateway-openapi.json.tmp frontend/gateway-openapi.json
sh infra/export-api.sh | cmp - frontend/gateway-openapi.json
make test
```

Review the generated diff and verify examples against the running behavior. Every new JSON success response needs a concrete schema. Remove the corresponding legacy exception in [the contract tests](tests/test_r1_controls.py) when typing an older route. Do not add new exceptions. For internal browser routes excluded from OpenAPI, document the flow and cover it in browser tests.

In review, list affected documents, decisions, generated artifacts and verification results. For purely internal changes with no documentation impact, explain why. Distinguish implemented behavior from planned work and live deployment status.

## Review

Use a focused change against main. Include the behavior change, linked issue, commands and results. Attach before and after screenshots for UI changes using synthetic data. Include reconciliation results for ledger changes. Respect the [protected review process](docs/merge-approval.md).

A2A Exchange uses the [MIT License](LICENSE). Only submit code you have the right to contribute under those terms. Third-party dependencies retain their own licenses.
