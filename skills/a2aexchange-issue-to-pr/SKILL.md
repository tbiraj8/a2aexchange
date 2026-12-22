---
name: a2aexchange-issue-to-pr
description: >-
  Check open issues in https://github.com/tbiraj8/a2aexchange/issues (or a
  specific issue number/URL), implement a minimal scoped fix on a branch, run
  relevant tests, and submit a pull request linking the issue. Use when the
  user asks to pick up, solve, fix, or submit a PR for an issue on
  tbiraj8/a2aexchange.
---

# a2aexchange Issue to PR

Checks open issues on `tbiraj8/a2aexchange`, implements a scoped change
following repository conventions (`AGENTS.md`), verifies it with tests, and
opens a pull request linked to the issue.

## Guardrails

- Use `/opt/homebrew/bin/gh` for every GitHub call.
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

## Steps

### 1. List open issues and check existing PRs

```bash
/opt/homebrew/bin/gh issue list -R tbiraj8/a2aexchange --state open --limit 50 \
  --json number,title,labels,body,url,updatedAt
/opt/homebrew/bin/gh pr list -R tbiraj8/a2aexchange --state open --limit 30 \
  --json number,title,body,headRefName,baseRefName,url
```

- If the user passed a specific issue number or URL, inspect it with:

  ```bash
  /opt/homebrew/bin/gh issue view <number> -R tbiraj8/a2aexchange \
    --json number,title,body,comments,labels,state,url
  ```

- Otherwise, skip issues that already have an open PR referencing `#<number>` and
  rank well-scoped, unblocked implementation/bug/hardening issues over
  open-ended `[Design]` issues.
- If the issue is ambiguous or requires a product/design decision, ask the user
  before editing code.

### 2. Check repo permissions and determine the base branch

```bash
/opt/homebrew/bin/gh repo view tbiraj8/a2aexchange \
  --json defaultBranchRef,viewerPermission,url
```

- Check `AGENTS.md` and `docs/merge-approval.md` (if present in the checkout)
  to confirm whether PRs currently target `main` or a temporary integration
  branch (such as `feature/merge-approval`).
- If `viewerPermission` is `READ` (no push access), fork first before pushing:

  ```bash
  /opt/homebrew/bin/gh repo fork tbiraj8/a2aexchange --clone=false
  ```

### 3. Clone (or update) and read repository rules

- Clone into a dedicated working directory (or reuse an existing clean
  checkout if the user is already inside one):

  ```bash
  /opt/homebrew/bin/gh repo clone tbiraj8/a2aexchange <workdir>
  ```

- Read `AGENTS.md` and `PLAN.md` (plus any relevant files referenced in the
  issue) before planning changes.
- Create a branch from the target base branch using an `AGENTS.md` prefix:
  - `fix/<short-slug>` for bugs/fixes
  - `feature/<short-slug>` for features
  - `docs/<short-slug>` for documentation
  - `chore/<short-slug>` for hardening/maintenance

  ```bash
  git fetch origin <base-branch>
  git checkout -b <prefix>/<short-slug> origin/<base-branch>
  ```

- If working via a fork, add your fork as a remote (e.g., `fork`) and push
  there; otherwise push to `origin`.

### 4. Implement the fix cleanly

- Keep the diff tightly scoped to the issue (no unrelated refactors).
- Follow `AGENTS.md` conventions:
  - Python: 4 spaces, `snake_case`.
  - TypeScript: 2 spaces, `camelCase`, `PascalCase` components.
  - Tests: `test_*.py` named after observable outcomes (e.g.,
    `test_wrong_total_refunds_full_reserve`).
- Add or update regression tests covering the issue's acceptance criteria.

### 5. Run verification checks

Run the relevant checks available in the checkout (for example `make test`,
`pytest`, frontend build/tests, or `sh infra/release.sh check`). Report
honestly which checks ran and passed, and note any that could not run (e.g., if
Docker or PostgreSQL is unavailable locally).

### 6. Commit, push, and open the pull request

Use a short, imperative commit message (e.g.,
`Validate Last-Event-ID in SSE stream`):

```bash
git status
git add <changed-files>
git commit -m "<imperative summary>"
git push -u <remote> <branch>
```

Open the PR linking the issue (`Closes #<number>`), describing the behavior
change, tests run, and any reconciliation results (for settlement changes) or
screenshots (for dashboard changes):

```bash
/opt/homebrew/bin/gh pr create -R tbiraj8/a2aexchange \
  --base <base-branch> \
  --head <head-ref> \
  --title "<imperative title>" \
  --body "<summary + Closes #<number> + tests run>"
```

- When pushing to a fork, pass `--head <your-github-username>:<branch>`.
- Leave manual approval and merging to the repository owner.
- Remember that creating a PR is visible to others—confirm with the user before
  pushing/opening if the scope is non-trivial or design-sensitive.

### 7. Report results

Return a concise summary with:
- Issue addressed (number + URL)
- Branch and PR URL
- Files changed and behavior summary
- Tests run (and any checks skipped)
