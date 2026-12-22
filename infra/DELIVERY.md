# Merge deployments

The [deployment workflow](../.github/workflows/deploy.yml) runs on pushes to
`main` and can be dispatched from `main`. Both require `main` to be the
repository's default branch. After the owner completes the bootstrap below,
the workflow runs the full verification suite and deploys the verified revision.
Keep PR protection on `main`. A direct push could also deploy if protection were removed.

## Pull request checks

[Marketplace checks](../.github/workflows/ci.yml) runs once per pull request
revision targeting `main`. A new revision cancels the previous run. The jobs
follow changed paths, so one branch can carry changes across components.

| Changed paths | Checks |
| --- | --- |
| `frontend/` | Frontend build, unit tests, hosted browser checks, and gateway smoke test |
| `backend/` | PostgreSQL tests, settlement benchmark, agent lab, and gateway smoke test. Preview and policy code also runs infrastructure tests. |
| `infra/` | CloudFormation lint and offline deployment tests. Hosted site files also run frontend checks. |
| `agents/` | Agent unit tests and protocol lab. Changes to the reference Python client also run settlement checks, and changes to the independent seller also run the gateway smoke test. |
| `evidence/benchmark.json` | Hosted homepage build and browser checks |
| Shared fixtures, Docker and Compose files | Checks for their consumers |
| `.github/` | Full suite |
| Root documentation and `docs/` | Path detection and the `Marketplace CI` summary |

The summary reports whether the selected jobs passed. Release verification
runs every component check and produces the hosted build used by deployment.

## Which resources change?

| Changed input | Automatic deployment |
| --- | --- |
| Frontend project, recorded benchmark or synthetic invoice documents | Build and test the hosted UI, upload the verified assets, demo and index to the existing site bucket, invalidate /, /index.html and /demo and compare live HTML |
| Backend, agents, fixtures or Compose packaging | Publish a private ZIP and update the IAM-only Lambda simulation in `a2aexchange-backend` |
| `infra/site.yaml` | Reconcile the published site stack, preserving the zone and routing parameters |
| `infra/backend.yaml` | Reconcile the runtime using the previously deployed ZIP unless code also changed |
| `infra/delivery.yaml` | Stop for owner review and a new bootstrap. CI cannot elevate its own role. |
| Root documentation or test code alone | Validate, without releasing unchanged components |

The first automatic run reconciles every component. Later runs compare Git tree
fingerprints with the last successful values in the private release bucket at
`state/deployed.json`. Each successful component saves its own checkpoint.
A failed upload or smoke test leaves that component eligible for retry.
Releases serialize, and a superseded revision cannot start deploying. Changes
that remove or replace resources or affect unapproved logical IDs stop for
review. DNS, certificate and bucket policy edits require the owner process in
[the hosting guide](README.md).

## Publishing the two pages

The release uploads demo.html as the extensionless S3 object `demo` with HTML content type before publishing index.html. CloudFront serves /demo directly. Repeat the owner bootstrap below for the delivery role's new object permission before releasing this change. Check both URLs after deployment.

## Production environment

Use one [GitHub deployment environment](https://github.com/tbiraj8/a2aexchange/settings/environments) named `prod` for both AWS workflows. The `merge-approval` environment remains a [separate review gate](../docs/merge-approval.md) with no AWS credentials.

1. Create `prod` before merging. Under deployment branches and tags, choose selected branches and tags. Add only the branch `main`, with no tag rules. Require owner approval and disable administrator bypass.
2. Verify the [OIDC subject](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) ends in `:environment:prod`. This makes the environment branch restriction essential. Run the bootstrap below to update the previous branch trust and the S3 demo permission.
3. Use the account that already hosts the site. Switching account IDs alone cannot migrate the site or DNS. Bootstrap sets `AWS_ACCOUNT_ID`, `AWS_REGION` and `AWS_DEPLOY_ROLE_ARN` in `prod`. For the optional [Free Plan alert](lab/README.md#optional-billing-alert-in-prod), use a separate budget role in that same environment.
4. After verifying the new setup, retire unused development settings and old trust policies. Keep the merge approval gate.

## One-time owner bootstrap

Use the AWS account with the existing site and GitHub OIDC provider. Run from
the repository root with an AWS CLI session, Python 3 and a GitHub CLI session
allowed to manage environment variables. Confirm the target account and audit
logging before creation. This owner operation creates a private release bucket,
bucket policy, narrowly scoped deploy role and Lambda execution role. It grants
no public API access. Storage, requests and logging can incur charges.

1. Run `python3 infra/bootstrap.py plan`. This checks the protected branch,
   immutable repository identity, OIDC audience and existing site. It creates
   a CloudFormation change set without executing it.
2. Review that change set in **CloudFormation → a2aexchange-delivery → Change sets**.
   Confirm the exact repository and environment trust and the four resources.
   Execute the reviewed change set and wait for completion.
3. Run `python3 infra/bootstrap.py connect`. This verifies the stack parameters
   and sets the three production delivery variables listed above.
   GitHub exchanges its [OIDC identity](https://docs.github.com/en/actions/reference/security/oidc)
   for temporary AWS credentials. Never add AWS access keys to GitHub.
4. Merge the reviewed workflow into the protected default branch. If already
   merged, run **Actions → Deploy marketplace → Run workflow → auto** there.
   Verify both smoke checks, the public site and the stack events in us-east-1.

Repeat bootstrap if environment trust changes or the site resources are
replaced. Limit workflow editing to trusted reviewers. The AWS
trust condition covers the repository and its prod environment. Review every workflow that uses it.
Keep the bootstrap role owner-managed. Never use the workflow to update itself
through IAM.

## Manual selection

Run **Deploy marketplace** from the default branch. All targets run validation.

| Target | Effect |
| --- | --- |
| `auto` | Retry any components that differ from their last successful release |
| `frontend` | Publish the verified browser build only |
| `backend` | Update Lambda code using the previously deployed runtime template |
| `infra` | Apply the two service templates and keep the deployed backend ZIP |
| `database` | Enable the DynamoDB receipt table and attach it to the existing Lambda with the current deployed template and code |
| `all` | Reconcile both templates and publish both components. Preserve the database setting. |

Initialize the runtime with `auto` or `all` before individual runtime operations.
The database starts disabled. Once enabled, CloudFormation preserves the
setting across releases. The table uses on-demand capacity, deletion protection
and retention. It stores synthetic requests and results by UUID. Conditional
writes return the original result on a matching retry and reject a changed
payload. There is no automatic data deletion or automatic table removal.

## Runtime boundary and recovery

The Lambda entry point is [backend/preview.py](../backend/preview.py). It runs
the same invoice matching and field checks as the local worker. Each invocation
is an independent simulation, with no shared credit balances. The ZIP includes
the backend source for traceability. FastAPI, PostgreSQL migrations, the worker
and the multi-process protocol lab do **not** run inside that function. Changes
to those files trigger packaging and tests but cannot change the live browser
simulation by themselves. The public site continues to use per-tab memory.

To exercise the private function from the Lambda console, use a fresh UUID
for each different order.

```json
{"request_id":"94ce651b-98cd-4526-93d8-8255cf5c372d","invoice_id":"demo-01","budget":10,"deadline_seconds":30,"scenario":"correct"}
```

Expect Standard to receive seven simulated credits. The release checks also
invoke a wrong total and expect a refund. With persistence enabled these test
receipts are stored as well.

A smoke failure after successful provisioning does not roll back live content
automatically. Fix or revert through a reviewed PR, then force the affected
target if reverting to an already checkpointed version. Inspect CloudFormation
events before retrying a failed first creation. Preserve retained data.
