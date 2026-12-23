---
name: a2aexchange-issue-to-pr
description: >-
  Check open issues in https://github.com/tbiraj8/a2aexchange/issues (or a
  specific issue number/URL), implement a minimal scoped fix on a branch, run
  relevant tests, and prepare a pull request linking the issue. Use when the
  user asks to pick up, solve, fix, or submit a PR for an issue on
  tbiraj8/a2aexchange.
---

# a2aexchange Issue to PR

Follow the [repository guidelines](../../AGENTS.md) for branch permissions, staging and owner handoff. Open a pull request only with explicit authorization.

## Guardrails

- Use `gh` for every GitHub call.
- Never push directly to `main` or the default base branch, never merge or
  approve PRs, and never bypass checks or TLS verification.
- Never start work on a `[Design]` decision issue automatically without user
  confirmation of the chosen direction. When picking an issue automatically,
  prefer well-scoped bug, hardening, or implementation issues.
- Never pass answer keys to sellers; preserve integer credits/cents, job-first
  row locking (then sorted accounts), and atomic balance + transfer + event
  commits.
- Before creating a PR, check whether an open PR already references the issue so
  you do not duplicate work.

## Repository context

Run commands from the project checkout. Resolve the repository once and verify it matches the requested upstream before using the examples.

```bash
REPO=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
printf '%s\n' "$REPO"
```

## Steps

### 1. List open issues and check existing PRs

```bash
gh issue list -R "$REPO" --state open --limit 50 \
  --json number,title,labels,body,url,updatedAt
gh pr list -R "$REPO" --state open --limit 30 \
  --json number,title,body,headRefName,baseRefName,url
```

- For a specific issue, set `ISSUE_NUMBER` to its numeric ID and inspect it.

  ```bash
  gh issue view "$ISSUE_NUMBER" -R "$REPO" \
    --json number,title,body,comments,labels,state,url
  ```

- Otherwise, skip issues that already have an open PR referencing `#<number>` and
  rank well-scoped, unblocked implementation/bug/hardening issues over
  open-ended `[Design]` issues.
- If the issue is ambiguous or requires a product/design decision, ask the user
  before editing code.

### 2. Check the target repository

Read [AGENTS.md](../../AGENTS.md), [PLAN.md](../../PLAN.md) and [review requirements](../../docs/merge-approval.md). Check the current branch and working tree with `git status -sb`.

### 3. Select the working branch

Keep related changes on the existing working branch. If a new branch is necessary, obtain explicit permission and follow the [branch naming and base rules](../../AGENTS.md#commits-and-pull-requests).

### 4. Implement the fix cleanly

- Keep the diff tightly scoped to the issue (no unrelated refactors).
- Add or update regression tests covering the issue's acceptance criteria.

### 5. Run verification checks

Run the relevant checks available in the checkout (for example `make test`,
`pytest`, frontend build/tests, or `sh infra/release.sh check`). Report
honestly which checks ran and passed, and note any that could not run (e.g., if
Docker or PostgreSQL is unavailable locally).

### 6. Prepare the owner handoff

Stage only the requested paths and check `git diff --cached --check`. Leave commits and pushes to the owner. Prepare an imperative title, behavior summary, issue link, test results and any relevant screenshots or reconciliation evidence.

If the owner has published the branch and authorized opening a PR, check for an existing PR again. Use the published head and target `main`. Include `Closes #<number>` only when the change resolves that issue. Leave approval and merging to the owner.

### 7. Run the internal PR review

After opening an authorized PR, invoke the [project review skill in internal mode](../a2aexchange-pr-review/SKILL.md#internal-review-after-pr-creation) for its URL. Include the settlement benchmark, code review and CI status in the handoff. Keep findings in the conversation. Do not post comments or create issues from this step.

### 8. Report results

Return a concise summary with:
- Issue addressed (number + URL)
- Branch and PR URL, if opened
- Files changed and behavior summary
- Tests run (and any checks skipped)
