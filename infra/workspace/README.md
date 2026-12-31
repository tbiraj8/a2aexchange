# Restricted AWS workspace

On 2026-12-29 the site release used main dfe74c1 plus local Quickstart and Protocol changes. The workspace uses the same code with the files here. Region is us-east-1. The public site and this internal synthetic trial have separate lifecycles. No partner invitations, real documents or payments.

## Workspace and site update on 2026-12-30

The restricted gateway and worker now run the application changes through `bbbc760`. The source archive for the previous files is on the host at `~/releases/bbbc760/previous.tar` and the rollback image is tagged `a2a-sandbox-exchange:pre-bbbc760`. No schema or infrastructure changes were required. The pre-release backup passed restore verification. Before rollback, confirm the running revision and check for active work and any subsequent database changes.

The [site](https://a2aexchange.net/) now links to [workspace sign-in](https://app.a2aexchange.net/) from the public header and homepage footer. The approved-network restriction still applies. Public API reference versions and the subsequent site release inventory are in the ignored local directory `private-study/launch-bbbc760/`. Compare current versions against `signin/after.json` before any rollback. The intermediate `signin/before.json` inventory already includes the operator API reference update. Keep earlier launch evidence for historical checks.

## Managed login

Use the [Cognito lifecycle guide](COGNITO.md) to create, connect and remove the identity stack. The December launch record below predates this integration. With Cognito enabled, open the dashboard and sign in with your invitation. Only agent clients continue to use workspace keys.

## Inventory and recovery

- The existing `a2aexchange-site` stack owns the website. Only versioned content changed. Local ignored `private-study/launch-dfe74c1/` contains before.json, after.json (initial release), guides.json (guide release), favicon.json (favicon release), developers.json (developer pages and navigation), previous.html and the workspace stack ID. Preserve those files for rollback.
- The new `a2aexchange-workspace` stack owns the Lightsail host, static address and app.a2aexchange.net A record. HTTPS and SSH allow only the Operator IPv4 /32. If it changes, review a CloudFormation change set updating only Operator. Reject host replacement. Port 80 serves ACME challenges only.
- On the host, ~/exchange contains the release, Docker Compose configuration, local secrets and preview scripts. Secrets must remain private. The database runs on a Docker volume. Lightsail snapshots are scheduled at 06:00 UTC. Daily PostgreSQL dumps are rotated in /var/backups/a2a. Check host logs with `sudo journalctl -t a2a-workspace`. Paging requires the notification configuration below.
- From the repository root use `sh infra/workspace/ssh.sh 'cd exchange && sudo docker compose ps'` with the authorized AWS session. The helper uses temporary credentials and verifies AWS host keys. For the dashboard, copy a seven-day key directly to the Mac clipboard using the command below. Owner requests also require a recent MFA assertion on the hardened trial. Clear the clipboard after use.

```sh
sh infra/workspace/ssh.sh 'cd exchange && sudo docker compose exec -T gateway python - key buyer < preview/workspace.py' | pbcopy
```

For renewal use the same helper with `renew buyer` instead of `key buyer`, then retrieve the new key. Restart the corresponding seller after renewing Python or Node. Do not renew revoked accounts.

## Remove only this launch on request

1. Run `python3 infra/workspace/verify_launch.py` from the repository root. This read-only check compares the saved stack identity, resource types, firewall, static IP attachment and current site versions with the launch inventory. Verify the account, region, current template and any later changes. Stop intake, drain jobs and reconcile. Before destroying a database that must be kept, export a final dump to approved private storage off the instance, restore to an isolated PostgreSQL database and compare balances and receipts. For migration, recreate the application role, update both services' database configuration and readiness dependencies, then verify before switching.
2. Delete only the recorded workspace stack through CloudFormation and wait for completion. This removes the app record, IP, instance, local volumes, keys and dumps. Check Lightsail for remaining associated snapshots or addresses and verify DNS removal. Do not assume a server stop ends charges. Review any independent copies before removing them.
3. For public site rollback, compare current S3 versions against the saved inventory. Identify only the exact versions added by this release. Stop on newer releases or concurrent changes. Restore the prior index version or re-upload previous.html if the seven-day noncurrent version window has expired. Remove only the published versions of demo, quickstart, protocol, developers, api-reference, developer-portal and openapi.json if still current. Invalidate /, /index.html, /quickstart, /protocol, /demo, /developers, /api-reference, /developer-portal and /openapi.json and verify the previous site. Allow cached HTML to expire before removing unused new asset versions. Preserve all earlier versions.
4. Leave the domain, hosted zone, existing website bucket, distribution, certificate, email and unrelated stacks intact. Record any retained exports. Past charges, audit history and public certificate records cannot be undone.


## Launch verification

The read-only launch check matched all three stack resources and four public releases (37 uploaded versions across 29 keys). The previous homepage dependencies remain present. The Lightsail plan costs $24 per month before snapshots and usage charges. No billing alarm was provisioned by this stack.

On 2026-12-29 both seller heartbeats were active. HTTPS readiness returned 200 and anonymous workspace access returned 401. The test paid seven credits and refunded a second seven-credit reserve for an incorrect delivery. After restart the buyer had 93 credits and none held. Reconciliation checked three accounts and two jobs with zero discrepancies on both the workspace and a temporary restore. The temporary database was dropped. Daily snapshot scheduling was enabled separately. This exercise did not restore a Lightsail snapshot or authorize partner access.

## Security rollout plan

The launch record above describes an earlier release. Keep the workspace operator-only until the checks below pass. No live changes are part of the repository tests.

| Order | Effort | Control | Release check |
| --- | --- | --- | --- |
| 1 | Small | SEC-04 dependency integrity | Rebuild from the hashed Python lock and review dependency updates. Enable repository dependency alerts and container scanning separately. |
| 2 | Small | SEC-06 HTTPS headers | Validate Nginx with the host certificate. Check dashboard navigation, API requests and downloads before enabling the one-year HSTS policy. |
| 3 | Medium | SEC-03 alerts | Configure a monitored HTTPS receiver, test delivery and check for missed runs from outside the host. |
| 4 | Medium | SEC-05 backups | Restore a pre-upgrade dump, reconcile it, and retain a protected off-host copy. Schedule a separate full-host recovery drill. |
| 5 | Larger | SEC-02 database roles | Drain active work and apply the migration steps below. Repeat the refund and audit permission tests on a disposable copy. |
| 6 | Larger | SEC-01 administrator MFA | Configure and validate the identity integration **before deploying the gateway**. Confirm recent MFA succeeds and missing or stale proofs fail for both administrator roles. |

### Build and test

Regenerate the lock after editing backend/requirements.txt with
`uv pip compile backend/requirements.txt --python-version 3.13 --universal --generate-hashes --no-header --no-emit-index-url -o backend/requirements.lock`.
Review the lock diff. The Docker build verifies wheel hashes and checks the direct pins offline.

Run `make test` and `bash infra/workspace/test.sh` from the repository root. The latter creates a temporary Compose project with no published ports. It pays a synthetic seller, reapplies migrations and grants to that populated volume, and checks the existing payment, balance and removal of stale grants. It provisions and rotates an operator key, exercises signed owner and operator requests through Nginx with an ephemeral certificate, and checks worker refunds. It restores a dump containing an overdue reservation and rejects a second dump containing a ledger discrepancy. This uses the current schema on both passes. A historical production snapshot, browser sign-in and external alert delivery need separate rehearsals.

### Alternative administrator identity without Cognito

Trial owner and operator requests require the workspace bearer key plus an RS256 JWT in `X-Exchange-MFA`. Configure a managed identity integration to issue an assertion for this API after MFA. For browser requests an authenticated reverse proxy must replace the incoming header with the signed assertion for the current user. The dashboard alone cannot acquire this assertion. Never put signing keys in the gateway or the browser.

Set these values in the host's private Compose environment before startup.

- `ADMIN_MFA_ISSUER` is the exact HTTPS issuer.
- `ADMIN_MFA_AUDIENCE` is a dedicated, single audience for this API.
- `ADMIN_MFA_PUBLIC_KEY` is the pinned RSA verification key in PEM form. Literal `\n` separators are supported. Coordinate key rotation with a gateway restart.
- `ADMIN_MFA_SUBJECTS` is a JSON object mapping full account names to immutable issuer subjects. For this trial include both `preview:owner` and `platform:operator`. For example, `'{"preview:owner":"owner-subject","platform:operator":"operator-subject"}'` illustrates the Compose dotenv quoting.

Require issuer claims `iss`, `aud`, `sub`, `exp`, `iat`, an `amr` array containing `mfa` and an integer `auth_time` within five minutes. Verify the issuer updates this time only after fresh authentication. Missing configuration or proofs block privileged access. Local demo, buyer and seller authentication remain unchanged.

### Deployment checks without Cognito

Run start.sh from a private interactive SSH terminal. Export `ACME_EMAIL` with a monitored contact before first issuance. Existing certificates are reused and existing account contacts are unchanged. Setup starts only reference sellers whose local credentials match a current, unrevoked account. It stops excluded services. Paused sellers can still heartbeat, but remain ineligible for awards. Keep the previous release and database backup available. The preflight validates the issuer, audience, RSA verification key and subject map before changing Nginx or the database. On first setup the script can generate the private .env file and stop at preflight until the identity settings are added. The trial readiness endpoint checks MFA configuration, schema health and the mounted synthetic answer file. Restore the matching release file and recreate the gateway if the mount is missing or changed. It does not establish that an administrator has successfully authenticated.

After services start, admin_smoke.py prompts for each privileged key and fresh assertion with echo disabled. On a new workspace, use a second private terminal to provision the platform operator once the gateway starts. Run `sudo docker compose exec -T gateway python -m backend.registry platform --role operator` from the deployed exchange directory. Protect the printed key. Existing installations reuse the provisioned operator. Use `--rotate` only for intentional reauthorization. It replaces the key for 24 hours, clears revocation and heartbeat, and preserves pause status. Apply roles.sql before gateway startup so readiness can read migration names. The worker has no migration history grant.

The smoke check uses local HTTPS with certificate validation. It verifies an owner operations response and successful operator reconciliation. Only a passing check prints the rollout confirmation. A failed check stops the script without automatic rollback. Keep access restricted, correct the configuration and repeat the checks before admitting traffic. Validate the browser identity proxy separately.

### Database upgrade and recovery

Keep `tests/fixtures/answers.json` under the release root readable by UID 10001 for the gateway’s read-only mount. Workers, migrations and restore checks need no fixtures beyond the invoices in the image. Run the restore helper from that root. Never mount the key into seller services. Stage the workspace shell scripts, admin_smoke.py, roles.sql, cron and trial overlay alongside the existing Compose files in the host release directory. Back up the database and private environment before the maintenance window. Run start.sh from the staged release after configuring MFA. It keeps the existing exchange role for migrations, generates distinct gateway and worker passwords on first use and installs the monitoring scripts. Do not use plain Compose startup for the initial upgrade. Repeat the migration and grants step for each schema change. The grants script resets explicit permissions on the dedicated public schema, its tables, sequences and functions before granting the listed access. Review new tables for required grants. Review inherited role memberships separately.

Daily backup verification uses a temporary PostgreSQL container with networking disabled. A second container shares its isolated loopback interface to reconcile the restored preview ledger. Only a verified dump replaces the daily file. This checks data recovery independently of role provisioning. Reapply roles.sql on a replacement host. Failed exports and verifications clean up their temporary dumps on exit. The health check requires at least 2 GiB free on both the backup and Docker storage filesystems. Size this threshold to fit the deployment and monitor backup age independently.

### Notification delivery

Deploy `preview/workspace.py` and `check.sh` with the matching gateway build. The five-minute check uses the same read-only reference seller selection as startup. It requires `db`, `gateway`, `worker` and each reference seller with a current matching key by service name. An intentionally excluded seller can remain stopped while reconciliation and overdue settlement checks continue. Among eligible sellers, the check alerts when no heartbeat is fresh. It ignores excluded reference accounts, buyer allowlists and busy slots. Full capacity alone is informational.

Run `sudo /usr/local/sbin/a2a-check` after rollout. If a required service is missing, inspect `sudo docker compose ps -a` and the preview status before restarting it. Restore the matching scripts and gateway image together on rollback.

Install a root-owned mode 0600 curl config at `/etc/a2a/alerts.curl` with a monitored HTTPS URL and any required authorization header. The hook sends only a JSON event named `workspace.health.failed` or `workspace.backup.failed`. Without a receiver, errors stay in the system journal. Arrange a controlled delivery test before relying on paging. The receiver should deduplicate repeated events. Monitor the scheduler externally because a stopped host cannot send a failure event.

### Lightsail cost notifications

For the next workspace CloudFormation update, set `BillingEmail` and review `LightsailBudgetUSD` (default 30 USD monthly, allowing headroom over the recorded $24 plan). A billing contact is required. Use one email address with a dotted domain and no empty labels. Replace any previous blank value explicitly. To remove the budget alone, revert the template through a reviewed change set. Check the change set for only the expected budget change and reject host replacement. After deployment verify the service filter, contact and actual monthly cost in AWS Budgets. This threshold covers all Amazon Lightsail charges in the account, including unrelated hosts. It excludes other services, emails when actual spend exceeds 80% or 100% or forecast spend exceeds 100% and never stops resources. The historical launch inventory predates this resource.
