# Owner approval on pull requests

GitHub [does not count a PR author's own review](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/reviewing-proposed-changes-in-a-pull-request).
For this solo repository, use a [protected Actions environment](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments).
An authorized owner may approve a run they triggered. Opening a PR does not grant anyone permission to approve.

## Activation order

1. In repository Settings → Environments, create `merge-approval`. Enable required reviewers and select `tbiraj8`. Leave **Prevent self-review** off. Disable administrator bypass. Store no secrets in this environment.
2. Publish the workflow on the PR branch. It runs on PRs targeting the current base `feature/merge-approval` and future `main`. Confirm **Manual Approval** waits for review. A green job on an unprotected environment is insufficient. Configure the environment and rerun before changing branch rules.
3. Edit the active `protect-main` ruleset. Keep the default branch target, PR requirement, empty bypass list, deletion and force-push protections. Require the **Manual Approval** status check from GitHub Actions. In the same save set required native approvals to zero and disable requirements for additional reviews or last-pusher approval. Keep other checks intact.
4. From the PR open Actions → Merge Approval → Review deployments. Inspect the head SHA and approve the environment. The job records that SHA without checking out code or deploying the app. Merge remains a separate owner action.
5. Verify a new commit requires a fresh approval, rejection blocks the merge, and users outside the reviewer list cannot approve. Retire the temporary feature base when the default branch becomes `main`.

This workflow assumes trusted write access. A contributor who can change the workflow could replace a job with one using the same check name. Before accepting untrusted code, enforce an independently controlled workflow or GitHub App and test that a modified PR cannot satisfy the gate without review.
