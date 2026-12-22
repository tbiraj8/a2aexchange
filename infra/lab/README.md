# Disposable AWS workspace

For a sustained $0 incremental AWS bill, run [the local workspace](../../docs/agent-sandbox.md). This optional lab tests a remote gateway and worker for four hours. It has no public API, real payments, backups, production data or DNS changes. Only the operator's SSH tunnel should reach it. Use synthetic invoices only.

[Free Plan eligibility](https://aws.amazon.com/free/free-tier-faqs/) is limited to new customers. The current term is up to six months. [Lightsail bills by the hour](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html) until deletion, including time stopped. Four hours at $12 per month costs roughly $0.07 before credits. Credits, other usage, overages and account restrictions can change the outcome. No alert or timer guarantees zero charges.

## New AWS account checklist

Keep domain registration and authoritative DNS for `a2aexchange.net` in the existing account. Use the new account for application hosting. This checklist documents the plan only. Supply actual values privately at setup time.

| Setting | Status |
| --- | --- |
| AWS account ID | TODO — replace the 11-digit placeholder `12345678912` with the verified 12-digit ID before launch |
| AWS account name | TODO — confirm with the account owner |
| Account plan | Free Plan, pending verification by the launcher |
| Promotional credits available | TODO — confirm the remaining balance in USD |
| Credit expiration date | TODO — record the AWS expiration date in YYYY-MM-DD format |
| Billing notification email | TODO — confirm the recipient and supply it through `EMAIL` |
| Region | Confirmed — `us-east-1` (N. Virginia) |

## GitHub development setup

The account owner first reviews [github.yaml](github.yaml) and deploys it once in the new account. The template trusts only the immutable GitHub repository identity and the `development` environment. Restrict that [GitHub environment](https://github.com/tbiraj8/a2aexchange/settings/environments) to deployments from **main** before creating the role. The [OIDC subject](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) identifies the environment instead of the branch. Require owner review for deployments where available.

From the repository root, confirm the caller account first. Set `CreateProvider=no` if the account already has the GitHub OIDC provider with audience `sts.amazonaws.com`.

```sh
aws sts get-caller-identity
aws cloudformation deploy --region us-east-1 --stack-name a2a-development-access \
  --template-file infra/lab/github.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides CreateProvider=yes
aws cloudformation describe-stacks --region us-east-1 --stack-name a2a-development-access \
  --query 'Stacks[0].Outputs'
```

Set these values under **Settings → Environments → development**. Keep the production repository variable unchanged. Do not share AWS access keys.

| GitHub setting | Value | Used for |
| --- | --- | --- |
| Variable `AWS_ACCOUNT_ID` | `AccountId` output | Expected role account, credentials action allowlist, STS and Free Plan checks |
| Variable `AWS_DEPLOY_ROLE_ARN` | `DeployRoleArn` output | Temporary OIDC credentials for the development budget |
| Variable `AWS_REGION` | `us-east-1` | Credentials action and AWS SDK clients |
| Variable `DEPLOY_ENVIRONMENT` | `development` | Validate the target and tag the stack |
| Variable `DOMAIN_NAME` | `dev.a2aexchange.net` | Validate and tag the stack without publishing DNS |
| Secret `BILLING_ALERT_EMAIL` | Owner's notification address | CloudFormation `NoEcho` parameter for AWS Budgets |

After the workflow reaches main, open **Actions → AWS development setup → Run workflow**. Start with `check` to verify identity and Free Plan eligibility without writing AWS resources. Choose `budget` to repeat those checks and create or update the account-wide `a2a-lab-budget` alert. Both operations require all six settings. The deployment role cannot launch Lightsail, change DNS or update its own trust. The production deployment remains separate.

## Inspect and start

From the repository root use Python 3.11+ with infra/requirements.txt installed, AWS CLI, Git and SSH. The default plan makes no API calls.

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

Save the printed LAB and HOST assignments. Verify the SSH host fingerprint through the Lightsail console. Run the following once after SSH is available. It sends committed files from HEAD and builds the sandbox on the VM.

```sh
HOST="$HOST" SSH_KEY="$SSH_KEY" bash infra/lab/connect.sh
```

Keep the terminal open. In another terminal set OWNER privately to the returned token and follow [Run one trade](../../docs/agent-sandbox.md#run-one-trade) starting at the API assignment. The seller runs on your machine. To reconnect use `ssh -i "$SSH_KEY" -N -L 127.0.0.1:5180:127.0.0.1:5180 "ubuntu@$HOST"`.

## Finish and verify

The schedule requests deletion of the session after four hours, even during an unfinished trade. All jobs and balances are disposable. Check CloudFormation events and Lightsail inventory after any interruption or scheduled expiry. If still present, delete only the printed session stack. After confirming the VM is gone remove its expiry stack too. Keep the account budget for subsequent trials.

```sh
aws cloudformation delete-stack --stack-name "$LAB"
aws cloudformation wait stack-delete-complete --stack-name "$LAB"
aws lightsail get-instances --query 'instances[].name'
aws cloudformation delete-stack --stack-name "$LAB-expiry"
```
