# Disposable AWS workspace

For a sustained $0 incremental AWS bill, run [the local workspace](../../docs/agent-sandbox.md). This optional lab tests a remote gateway and worker for four hours. It has no public API, real payments, backups, production data or DNS changes. Only the operator's SSH tunnel should reach it. Use synthetic invoices only.

[Free Plan eligibility](https://aws.amazon.com/free/free-tier-faqs/) is limited to new customers. The current term is up to six months. [Lightsail bills by the hour](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html) until deletion, including time stopped. Four hours at $12 per month costs roughly $0.07 before credits. Credits, other usage, overages and account restrictions can change the outcome. No alert or timer guarantees zero charges.

## Inspect and start

From the repository root use Python 3.11+ with infra/requirements.txt installed, AWS CLI, Git and SSH. The default plan makes no API calls.

```sh
python3 infra/lab/launch.py
```

Only proceed in a dedicated eligible account. Select its AWS profile and set EMAIL, ACCOUNT (12 digits), IP (your public IPv4), KEY_NAME (existing regional Lightsail key pair) and SSH_KEY (local private key path). The following commands create resources. The budget watches net account cost after credits. Billing data may lag. Check credit usage separately.

```sh
export AWS_DEFAULT_REGION=us-east-1
aws sts get-caller-identity
aws cloudformation deploy --stack-name a2a-lab-budget --template-file infra/lab/budget.yaml --parameter-overrides Email="$EMAIL"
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
