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

## Locked Python environments

Use a fresh virtual environment per row. The PR infrastructure job checks `infra/aws` before installing the larger lint environment so deployment dependencies must resolve on their own. The [Python setup action](.github/actions/setup-python/action.yml) runs the same install and checks for workflow jobs. Run these commands from the repository root with the indicated base path. Docker installs the backend and agent locks during builds.

| Environment | Base path | Python for lock generation |
| --- | --- | --- |
| Gateway, worker, preview and experiments | `backend/requirements` | 3.13 |
| Agent lab and client tests | `agents/requirements` | 3.13 |
| Deployment and budget jobs | `infra/aws` | 3.13 |
| Infrastructure tests and hosted checks | `infra/requirements` | 3.11 |
| Static analysis | `.github/analysis` | 3.13 |

```sh
base=.github/analysis
python -m pip install --require-hashes --only-binary=:all: -r "$base.lock"
python -m pip install --no-index --no-deps -r "$base.txt"
python -m pip check
```

To update a dependency, edit the direct pins in the corresponding `.txt`, set `base` as above and regenerate with the Python version in the table. Changes to `infra/aws.txt` require regenerating both infrastructure locks. Review all affected versions and hashes and verify a clean install before staging.

```sh
version=3.13
uv pip compile "$base.txt" --python-version "$version" --universal --generate-hashes --no-header --no-emit-index-url -o "$base.lock"
```

## Static analysis

With the analysis environment active, run `python .github/analyze.py` and `python -m unittest discover -s .github`. Ruff checks Python errors, common bugs, async misuse and stale suppressions. ShellCheck rejects warnings and errors in shell scripts. Run `npm ci && npm run check` in `frontend/` for Prettier coverage of source files, top-level HTML, browser test scripts and `frontend/tests/*.test.mjs`, plus TypeScript checks including unused locals and parameters.

Production Python functions have a cyclomatic complexity limit of 15. The [reviewed baseline](.github/analyze.py) caps seven existing functions by file and name. New exceptions and increases fail CI. Lower or remove the corresponding bound when simplifying a function. Explain any proposed exception in review.
