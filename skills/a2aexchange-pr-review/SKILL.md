---
name: a2aexchange-pr-review
description: >-
  Review open pull requests (or a specific PR number/URL) in
  https://github.com/tbiraj8/a2aexchange, post comment-only code reviews for
  unreviewed commits, and create GitHub issues for substantive concerns. Use
  when the user asks to review PRs on tbiraj8/a2aexchange, run the a2aexchange
  PR review, or check new PRs on that repository.
---

# a2aexchange PR Review

Reviews pull requests on `tbiraj8/a2aexchange`, posts a **comment-only** review
for each unreviewed commit SHA, and creates GitHub issues for substantive
concerns while avoiding duplicates.

## Guardrails

- Read [SKILL.md](/Users/alt/.gemini/config/plugins/github/skills/github/SKILL.md)
  first for GitHub CLI conventions if you have not already read it in this session.
- Use `/opt/homebrew/bin/gh` for every GitHub call.
- Post **comment-only** reviews (`--comment`). Never approve, request changes,
  merge, close, or edit a PR.
- If `gh` fails with a TLS/certificate or authentication error, stop and report
  the exact error clearly. Never bypass TLS verification or pass insecure flags.

## Steps

### 1. Select PRs to review

- If the user specified a PR number or URL, inspect that PR directly.
- Otherwise, list open PRs:

  ```bash
  /opt/homebrew/bin/gh pr list \
    -R tbiraj8/a2aexchange --state open --limit 20 \
    --json number,title,author,isDraft,headRefOid,url,updatedAt
  ```

- Skip draft PRs unless the user explicitly asked to review a specific draft.
- If there are no open non-draft PRs to review, report that and stop.

### 2. Check whether the latest commit was already reviewed

For each target PR `<number>`:

```bash
/opt/homebrew/bin/gh pr view <number> \
  -R tbiraj8/a2aexchange \
  --json title,body,author,baseRefName,headRefName,headRefOid,files,reviews,comments,statusCheckRollup,url
```

Check whether any existing review or comment body already contains:

```html
<!-- a2aexchange-review-sha:<headRefOid> -->
```

If present, skip this PR (already reviewed at its latest commit) unless the user
explicitly asks for a fresh re-review.

### 3. Inspect changes and CI checks

```bash
/opt/homebrew/bin/gh pr diff <number> -R tbiraj8/a2aexchange --name-only
/opt/homebrew/bin/gh pr diff <number> -R tbiraj8/a2aexchange
/opt/homebrew/bin/gh pr checks <number> -R tbiraj8/a2aexchange
```

For large PRs, inspect diffs file-by-file or read targeted slices via `gh api`
rather than truncating critical changes.

### 4. Post a comment-only review

Write a constructive, structured review covering:

1. **Summary** of what the PR changes
2. **Bugs, correctness issues, and edge cases** (cite file paths and line numbers)
3. **Security, auth, validation, and error handling concerns**
4. **Tests and coverage gaps**
5. **Maintainability and notable style nits**
6. **CI status** (note any failing or pending checks)

End the review body with this exact marker on its own line:

```html
<!-- a2aexchange-review-sha:<headRefOid> -->
```

Post it as a comment-only review:

```bash
/opt/homebrew/bin/gh pr review <number> \
  -R tbiraj8/a2aexchange --comment --body "<review>"
```

If GraphQL returns `HTTP 403`, fall back to the REST API:

```bash
/opt/homebrew/bin/gh api \
  -X POST repos/tbiraj8/a2aexchange/issues/<number>/comments \
  -f body="<review>"
```

### 5. Create GitHub issues for substantive concerns

Only file issues for **substantive concerns**: bugs, security vulnerabilities,
correctness/logic errors, broken error handling, or missing critical tests. Do
**not** file issues for minor style nits.

1. List open issues first to prevent duplicates:

   ```bash
   /opt/homebrew/bin/gh issue list \
     -R tbiraj8/a2aexchange --state open --limit 50 \
     --json number,title,body,url
   ```

2. Assign each concern a stable marker:

   ```html
   <!-- a2aexchange-pr-issue:pr-<number>:<short-kebab-slug> -->
   ```

3. If no open issue already contains that marker, create the issue linking back
   to the PR, citing exact file paths/lines, explaining the risk, and suggesting
   a fix:

   ```bash
   /opt/homebrew/bin/gh issue create \
     -R tbiraj8/a2aexchange \
     --title "[PR #<number>] <concise concern title>" \
     --body "<details + PR URL + marker>"
   ```

   If GraphQL returns `HTTP 403`, fall back to the REST API:

   ```bash
   /opt/homebrew/bin/gh api \
     -X POST repos/tbiraj8/a2aexchange/issues \
     -f title="[PR #<number>] <concise concern title>" \
     -f body="<details + PR URL + marker>"
   ```

### 6. Report results

Return a concise summary listing:

- Each PR reviewed (with URL)
- Each PR skipped (and why)
- Each issue created (with URL) or skipped as a duplicate
- Any errors encountered
