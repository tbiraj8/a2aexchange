# Disposable AWS workspace

For a sustained $0 incremental AWS bill, run [the local workspace](../../docs/agent-sandbox.md). This optional lab tests a remote gateway and worker for four hours. It has no public API, real payments, backups, production data or DNS changes. Only the operator's SSH tunnel should reach it. Use synthetic invoices only.

Check [Free Plan eligibility](https://aws.amazon.com/free/free-tier-faqs/) and [Lightsail billing](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html) for the selected account and bundle before launch. No alert or timer guarantees zero charges.

## Optional billing alert in prod

Use the same GitHub environment, `prod`, as [site delivery](../DELIVERY.md#production-environment). The lab has no separate deployment environment. Keep domain registration and DNS in the existing account. Only configure the GitHub billing workflow for the account selected by `prod`. To test in a separate account use the local CLI below and leave site delivery unchanged.

First follow the production environment protection instructions. Run `gh api 'repos/{owner}/{repo}/actions/oidc/customization/sub' --jq .sub_claim_prefix` and compare the returned prefix plus `:environment:prod` with the exact subject in [github.yaml](github.yaml). Stop if they differ.

The account owner reviews and deploys the budget access stack once. Check the caller account before deploying. Set `CreateProvider=no` when the account already has a GitHub OIDC provider with the audience `sts.amazonaws.com`. If a previous access stack owns that provider, update the same stack and review the role replacement instead of creating a duplicate provider.

```sh
aws sts get-caller-identity
aws cloudformation deploy --region us-east-1 --stack-name a2a-prod-budget-access \
  --template-file infra/lab/github.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides CreateProvider=yes
aws cloudformation describe-stacks --region us-east-1 --stack-name a2a-prod-budget-access \
  --query 'Stacks[0].Outputs'
```

In `prod`, check that `AWS_ACCOUNT_ID` matches the `AccountId` output and `AWS_REGION` is `us-east-1`. Set these additional values only for the optional Free Plan workflow.

| GitHub setting | Value |
| --- | --- |
| Variable `AWS_BUDGET_ROLE_ARN` | `BudgetRoleArn` output for the limited billing role |
| Variable `DEPLOY_ENVIRONMENT` | `prod` |
| Variable `DOMAIN_NAME` | `a2aexchange.net` for the budget tag |
| Secret `BILLING_ALERT_EMAIL` | Owner's notification address |

Run **Actions → AWS production budget** from main with `check` first, then `budget` to create or update the alert. The checks require an active Free Plan. The budget role cannot launch compute, change DNS or publish the site. Keep `AWS_DEPLOY_ROLE_ARN` reserved for site delivery.

## Inspect and start

From the repository root use Python 3.11+ with [the infrastructure lock](../../CONTRIBUTING.md#locked-python-environments) installed, AWS CLI, Git and SSH. The default plan makes no API calls.

```sh
python3 infra/lab/launch.py
```

Only proceed in a dedicated eligible account. Select its AWS profile and set ACCOUNT (12 digits), IP (your public IPv4), KEY_NAME (existing regional Lightsail key pair) and SSH_KEY (local private key path). The following commands create resources. The budget watches net account cost after credits. Billing data may lag. Check credit usage separately.

```sh
export AWS_DEFAULT_REGION=us-east-1
aws sts get-caller-identity
# Only if managing the budget locally, set EMAIL and run the following command.
# aws cloudformation deploy --stack-name a2a-lab-budget --template-file infra/lab/budget.yaml --parameter-overrides Email="$EMAIL"
python3 infra/lab/launch.py --start --account "$ACCOUNT" --ip "$IP" --key "$KEY_NAME"
```

The launcher checks [account plan state](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_freetier_GetAccountPlanState.html), requires at least $1 and more than 24 hours remaining, then creates a session and a separate EventBridge Scheduler stack with a scoped IAM role. If an API or permission is unavailable, check for partial resources and use local mode. Never launch session.yaml alone. An interrupted launch before the timer is ready can leave a host behind.

Save the printed LAB and HOST assignments. Verify the SSH host fingerprint through the Lightsail console. Run the following after SSH is available. Subsequent runs reopen the tunnel and keep the original credentials. On first connection, set `EXCHANGE_PACKAGE` to the local path of the trusted Linux AMD64 `a2aexchange.tar.gz` artifact to install the tested image without building on the VM. Keep the trusted build’s matching `a2aexchange.tar.gz.sha256` beside the archive. The installer verifies it before upload. Use a current bundle containing `compose.yaml`, `exchange.tar`, `tests/fixtures/answers.json` and `tests/fixtures/responses.json`. The installer extracts those four files on the operator host and Compose mounts both fixtures read-only for the gateway and worker. If extraction fails, check the archive contents with `tar -tzf` and retry with a complete verified build. The seller stays local and receives no fixtures. With no archive specified, the script sends committed files from HEAD and builds the sandbox on the VM. Reconnecting skips installation.

```sh
HOST="$HOST" SSH_KEY="$SSH_KEY" bash infra/lab/connect.sh
```

Keep the terminal open. In another terminal set `OWNER` privately to the returned token and `API` to the tunnel URL printed by [connect.sh](connect.sh) with `/api` appended. Follow [Run one trade](../../docs/agent-sandbox.md#run-one-trade) starting at the `register_agent` function. The seller runs locally. Rerun the connection script to reopen the tunnel.

## Finish and verify

The schedule requests deletion of the session after four hours, even during an unfinished trade. All jobs and balances are disposable. Check CloudFormation events and Lightsail inventory after any interruption or scheduled expiry. If still present, delete only the printed session stack. After confirming the VM is gone remove its expiry stack too. Keep the account budget for subsequent trials.

```sh
aws cloudformation delete-stack --stack-name "$LAB"
aws cloudformation wait stack-delete-complete --stack-name "$LAB"
aws lightsail get-instances --query 'instances[].name'
aws cloudformation delete-stack --stack-name "$LAB-expiry"
```
