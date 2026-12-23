# Pull request reviews on main

The `protect-main` ruleset requires a pull request and the **Marketplace CI** check. It blocks force pushes and branch deletion. The separate `main-review` ruleset requires one approving review. A comment alone does not count. Leave approval and merging to the owner under the [repository guidelines](../AGENTS.md#commits-and-pull-requests). Agents must never use an owner exception.

Inspect the active rules and any exceptions from the repository checkout.

```sh
gh api 'repos/{owner}/{repo}/rules/branches/main'
gh api 'repos/{owner}/{repo}/rulesets' --jq '.[] | [.name, .enforcement, ._links.html.href]'
```

Keep the minimum review count at zero in `protect-main`. The separate `main-review` ruleset supplies the approval requirement. Keep the CI check in the ruleset with no bypass list. If renaming the check, coordinate the workflow and ruleset changes so that the required check continues to run on every PR.

GitHub enforces reviews through branch rules. The former `merge-approval` environment is unused. The `prod` environment controls AWS deployment after merge.
