# Contributing to A2A Exchange

Start with the [preview](docs/agent-sandbox.md#one-command-preview) and [acceptance criteria](PLAN.md). Discuss changes to trading rules, financial semantics or public inputs in an issue before implementing them. Use [private reporting](SECURITY.md) for security concerns.

## First change

1. Reproduce the behavior with a synthetic example. Keep invoice inputs, recorded responses and private answer keys separate. Never include real contact details, invoices, logs with credentials or live API keys.
2. Use four spaces and snake_case in Python. Use two spaces, camelCase and PascalCase components in TypeScript. Keep service credits and invoice amounts separate.
3. Add an outcome-based regression test. For settlement, race independent database connections and check balances, one settlement and conservation of credits. For an application form change, test explicit consent, retries and private review.
4. Run the relevant [verification commands](README.md#verification). Website changes need the hosted browser checks. For research intake, follow the [pilot runbook](infra/pilot/README.md).

## Review

Use a focused change against main. Include the behavior change, linked issue, commands and results. Attach before and after screenshots for UI changes using synthetic data. Include reconciliation results for ledger changes. Respect the [protected review process](docs/merge-approval.md).

The project owner has not selected a repository license. Discuss contribution terms with the maintainer before submitting code. Third-party dependencies retain their own licenses.
