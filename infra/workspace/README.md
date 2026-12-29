# Restricted AWS workspace

On 2026-12-29 the site release used main dfe74c1 plus local Quickstart and Protocol changes. The workspace uses the same code with the files here. Region is us-east-1. The public site and this internal synthetic trial have separate lifecycles. No partner invitations, real documents or payments.

## Inventory and recovery

- The existing `a2aexchange-site` stack owns the website. Only versioned content changed. Local ignored `private-study/launch-dfe74c1/` contains before.json, after.json (initial release), guides.json (guide release), favicon.json (favicon release), developers.json (developer pages and navigation), previous.html and the workspace stack ID. Preserve those files for rollback.
- The new `a2aexchange-workspace` stack owns the Lightsail host, static address and app.a2aexchange.net A record. HTTPS and SSH allow only the Operator IPv4 /32. If it changes, review a CloudFormation change set updating only Operator. Reject host replacement. Port 80 serves ACME challenges only.
- On the host, ~/exchange contains the release, Docker Compose configuration, local secrets and preview scripts. Secrets must remain private. The database runs on a Docker volume. Lightsail snapshots are scheduled at 06:00 UTC. Daily PostgreSQL dumps are rotated in /var/backups/a2a. Check host logs with `sudo journalctl -t a2a-workspace`. This does not page an operator.
- From the repository root use `sh infra/workspace/ssh.sh 'cd exchange && sudo docker compose ps'` with the authorized AWS session. The helper uses temporary credentials and verifies AWS host keys. For the dashboard, copy a seven-day key directly to the Mac clipboard using the command below. Substitute owner for buyer only for admin tasks. Clear the clipboard after use.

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
