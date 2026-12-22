# Pull request reviews on main

Two active GitHub rulesets target the default branch, `main`.

| Ruleset | Required for merge | Exception |
| --- | --- | --- |
| [protect-main](https://github.com/tbiraj8/a2aexchange/rules/30183798) | A pull request and the GitHub Actions **Marketplace CI** check. Force pushes and branch deletion are blocked. | None |
| [main-review](https://github.com/tbiraj8/a2aexchange/rules/30262797) | One approving GitHub PR review | Only `tbiraj8` can bypass this rule when merging a pull request. |

The exception follows the person merging. If someone else merges an owner-authored PR, they still need an approving review. A comment alone does not count. When merging without a review, the owner can select the [PR-only bypass](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository) in GitHub after CI passes. The owner must perform that action personally.

Keep the minimum review count at zero in `protect-main`. The separate `main-review` ruleset supplies the approval requirement. Keep the CI check in the ruleset with no bypass list. If renaming the check, coordinate the workflow and ruleset changes so that the required check continues to run on every PR.

GitHub enforces reviews through branch rules. The former `merge-approval` environment is unused. The `prod` environment controls AWS deployment after merge.
