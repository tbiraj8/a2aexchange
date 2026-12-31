# Cognito for the restricted trial

The [identity stack](cognito.yaml) is independent of [workspace hosting](stack.yaml). CloudFormation owns the pool, managed login domain, branding, public OAuth client and invited users. It creates no IAM roles, identity pool, DNS records, long-lived AWS access keys or application secrets. The existing host, PostgreSQL data and ledger remain under the workspace lifecycle.

The rollout targets the existing operator-restricted `app.a2aexchange.net` workspace in `us-east-1`. The public site and local demo are unchanged. The dedicated Cognito Essentials pool can incur charges. Keep the workspace network restrictions in place.

## Create

Run from the repository root with the dependencies in [the infrastructure lock](../../CONTRIBUTING.md#locked-python-environments), the AWS CLI and an authorized temporary AWS session. Verify the account before running the commands. The deployment identity needs CloudFormation stack lifecycle access and permission to manage the template's Cognito resources. Configuration reads the pool, MFA settings, client and invited users, then uses the existing Lightsail SSH helper. No AWS credentials are sent to the application.

**The --invite option sends invitation emails.** Only use approved, distinct recipient addresses. The script prompts privately, creates a stack named `a2aexchange-identity`, prints its ARN and waits. The ARN identifies this exact stack throughout its lifecycle. Keep it with the private deployment inventory.

```sh
aws sts get-caller-identity
python3 infra/workspace/identity.py create --invite
```

To deploy the pool and login resources before the recipients are known, use the two commands below instead. The first creates the stack with zero users. Save the returned ARN as `IDENTITY_STACK_ID`. Run the second command only when the invitation recipients are approved. It reuses the same deployed template and creates the accounts in a CloudFormation update.

```sh
python3 infra/workspace/identity.py create
python3 infra/workspace/identity.py enroll --stack-id "$IDENTITY_STACK_ID"
```

| Username | Exchange principal | Access |
| --- | --- | --- |
| owner | preview:owner | Workspace operations and administration |
| operator | platform:operator | Platform monitoring, ledger checks, audit history, award controls and workspace suspension |
| buyer (optional) | preview:buyer | Existing buyer wallet, grants and marketplace |

The template provisions one person per role. There is no self-registration. The configured addresses receive initial credentials and are trusted for recovery. Temporary passwords expire after three days. Users set their own passwords and enroll a TOTP authenticator in Cognito managed login. Enroll both administrators before relying on the workspace. Keep invitation and MFA enrollment data private.

## Operator console

Sign in as `operator`. Select a metric or job outcome to inspect the underlying records. The chart covers all time. Job search and filters cover the latest 100 jobs platform-wide. Agents shows heartbeat times, balances and occupied slots. A busy seller is online with no free capacity. Select **Ledger health** to run a fresh reconciliation.

The overview refreshes every 15 seconds while visible. Use **Refresh** to reload audit history and **Load older events** to extend the search. Expand an event for its actor, reason and reference.

**Pause new awards** blocks new assignments across workspaces. Refunds continue. For an incident confined to a single workspace, expand its row in **Workspaces**. **Suspend workspace** blocks trading and refunds reserved jobs immediately. Restoring access cannot reverse those refunds. Both controls require confirmation and a reason recorded in the audit log.

## Connect and validate

Stage the updated workspace release per the [workspace runbook](README.md#database-upgrade-and-recovery) before startup. Set `IDENTITY_STACK_ID` to the returned ARN in your shell. The configuration command checks the managed stack tag, MFA policy, app client and immutable Cognito user IDs. It writes only the pool ID, client ID, domain and account-to-subject mapping to a private file at `~/exchange/.env.cognito` on the host.

```sh
python3 infra/workspace/identity.py configure --stack-id "$IDENTITY_STACK_ID"
sh infra/workspace/ssh.sh -t 'cd exchange && bash start.sh'
```

Startup checks Cognito signing keys, migrates the database and creates a missing platform operator once. Existing principals retain their permissions, revocation status and expiry. When prompted, use separate browser profiles for the owner and operator. Open the dashboard and sign in with each account. Leave both dashboards open. The rollout waits up to five minutes for both protected overviews and successful operator reconciliation. If initial enrollment exceeds this window, complete enrollment, repeat the verification below and sign in again when it starts. A failure leaves the network restriction in place and requires investigation.

```sh
sh infra/workspace/ssh.sh 'cd exchange && sudo docker compose exec -T gateway python -m backend.cognito verify'
```

## Authentication and revocation

The gateway starts an [authorization code flow with PKCE](https://docs.aws.amazon.com/cognito/latest/developerguide/authorization-endpoint.html) and requests fresh login. It checks the browser-bound state, exchanges the code server-side, and validates the RS256 signature, issuer, app client, token type, nonce, expiry, subject and recent authentication time. MFA is enforced by the dedicated pool. Recheck the pool settings after configuration changes. The configured subject binds the human to one existing exchange principal. Email and browser-selected roles never grant access.

The gateway discards provider tokens after verification. It stores a hash of an opaque session cookie and requires a separate request token for protected API calls. Logout deletes the database session and clears the managed login session through [Cognito logout](https://docs.aws.amazon.com/cognito/latest/developerguide/logout-endpoint.html). Session rows are excluded from scheduled exports.

Agent clients retain scoped keys. With Cognito enabled, owner and operator keys cannot authenticate API requests. Existing trial grants initially last seven days. Follow the existing credential renewal process for preview accounts. For the platform operator, use the registry rotation command on the host and discard the unused key with stdout redirected to /dev/null. Do not renew revoked accounts. Key rotation, local revocation and grant expiry invalidate browser access. Disabling only the Cognito user or deleting the pool can leave active dashboard access in place for up to eight hours. For immediate removal also revoke the exchange principal or invalidate its sessions.

## Browser session policy

| Role | Maximum from authentication | Idle timeout | Administrative writes |
| --- | --- | --- | --- |
| Owner and operator | 8 hours | 30 minutes | MFA sign-in less than 5 minutes old |
| Buyer | 5 minutes or earlier ID token expiry | No renewal | No administrative access |

Cognito ID token expiry is checked at sign-in. Admin monitoring uses a separate server session so it can continue after that token expires. PostgreSQL evaluates MFA freshness, idle and maximum deadlines. The dashboard follows shortened and extended deadlines and warns two minutes before expiry. Clicks, key presses and scrolling in a visible tab renew the idle deadline at most once every 15 seconds. Background refreshes and simply leaving the tab open do not renew it. Activity in one tab also updates the shared browser session. The original authentication time and exchange grant expiry limit every renewal.

After five minutes, monitoring continues. When the gateway reports `reauth_required`, the dashboard offers **Sign in again with MFA** before editing. Older poll responses, including authorization errors, cannot supersede a newer applied session. A protected change prompts you to sign in again with Cognito and your authenticator. Cancel to keep monitoring. If you continue, review the current state and resubmit the change after login. Unsaved input is discarded and no request is replayed. The five-minute rollout verification window is independent of the session length.

### Upgrade and rollback

Apply migration `015_session_activity.sql` and the matching `roles.sql` through the workspace rollout before serving the new gateway and dashboard. Only the gateway needs the extra column update privilege on `browser_sessions.expires_at`. The original authentication time is read-only after insertion. Existing sessions expire on their old schedule and require another sign-in for writes or renewal. Cognito token lifetimes and pool settings stay unchanged.

Check both admin dashboards in separate profiles. After five minutes verify that reading still works and a change requests fresh authentication. Leave a profile idle and check that it signs out after 30 minutes. For rollback, stop gateway traffic, clear the ephemeral `browser_sessions` rows before starting the old build, and reapply the matching grants. This prevents the old gateway from accepting longer sessions without checking MFA freshness. The nullable migration column can remain in place.

## Remove

If retaining the workspace, first configure the alternative administrator MFA provider described in the [workspace runbook](README.md#alternative-administrator-identity-without-cognito). The detach command checks the pool ID and alternative configuration, clears browser sessions, removes the generated environment file and recreates the gateway. Run the alternative administrator checks before deleting Cognito. If retiring the entire host, follow the workspace export and teardown steps instead and skip detach.

```sh
python3 infra/workspace/identity.py detach --stack-id "$IDENTITY_STACK_ID"
sh infra/workspace/ssh.sh -t 'cd exchange && python3 admin_smoke.py'
```

**Destructive operation.** The following command permanently removes the users, MFA enrollments, app client, branding, hosted domain and user pool through CloudFormation. It verifies the full identity stack ARN and management tag and waits for deletion. It does not delete the independent hosting stack, application accounts, audit records, backups or ledger. Recreating the identity stack generates new user IDs. Repeat configuration and enrollment.

```sh
python3 infra/workspace/identity.py destroy --stack-id "$IDENTITY_STACK_ID"
```

## Offline verification

Run `make test`, `bash infra/workspace/test.sh`, `python3 -m unittest discover -s infra/tests` and `cfn-lint -r us-east-1 -t infra/workspace/cognito.yaml`. In frontend run `npm run build -- --mode gateway && node cognito-test.mjs` with Chrome installed. These checks use synthetic identities, a local signing key, mocked AWS calls and browser fixtures. A live enrollment, MFA, recovery, sign-out and stack deletion rehearsal still requires an authorized disposable AWS rollout.
