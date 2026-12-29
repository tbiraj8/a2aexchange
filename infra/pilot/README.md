# Research applications

This feature records requests for a research interview. It creates no trade account, sends no email and never accesses the exchange database. The public API accepts submissions only. The reviewer dashboard runs on the operator's machine.

## Local preview

From the repository root with installed frontend dependencies, run

```sh
(cd frontend && npm run build:hosted)
python3 -m infra.pilot.review --temporary
```

Open the printed local site and private review links in a trusted browser. Use synthetic contacts only. Stop the server to discard the temporary database and invalidate the review link. Omit `--temporary` for a persistent local SQLite file in ignored `private-study/applications.sqlite`. Local expiry cleanup occurs on access. Never commit or share this file, the review link or credentials. Do not expose the loopback server through a proxy.

Run `node infra/pilot/test.mjs` after the build to test the form with a disposable database. Run `python3 -m unittest discover -s infra/tests` with [infrastructure dependencies](../requirements.txt) installed.

## Before accepting real submissions

1. Confirm the contact mailbox, privacy notice, US East storage, reviewer authorization and retention choice with the owner. The proposed policy allows 90 days of review. DynamoDB TTL deletion is asynchronous. The notice must reflect any changes. Keep the old site live until the endpoint is verified.
2. Use an existing private deployment bucket in us-east-1. Package only `intake.py` at the root of a ZIP. Set `BUCKET` and `ZONE` to the release bucket and existing public hosted zone ID. Check for existing pilot DNS records before creating the stack.

```sh
mkdir -p dist
python3 -m zipfile -c dist/intake.zip infra/pilot/intake.py
digest=$(shasum -a 256 dist/intake.zip | cut -d' ' -f1)
aws s3 cp dist/intake.zip "s3://$BUCKET/pilot/$digest.zip" --region us-east-1
aws cloudformation deploy --region us-east-1 --stack-name a2aexchange-pilot \
  --template-file infra/pilot/stack.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides HostedZoneId="$ZONE" ArtifactBucket="$BUCKET" ArtifactKey="pilot/$digest.zip" \
  --no-execute-changeset
```

3. Review the change set before execution. The API, Lambda, DynamoDB, DNS and related services can incur charges. Ensure the application writer has only PutItem permission. The operator should use a short-lived, MFA-backed session scoped to Scan, UpdateItem and DeleteItem on the stack's Table output. There is no public review endpoint.
4. Verify HTTPS and preflight from the apex origin. Use synthetic records to test both roles, duplicate submissions, validation failures, throttling, expiration filtering and deletion. The honeypot and API throttle are basic protections. Origin headers and email addresses can be forged. Confirm identity separately before acting on requests. Monitor abuse and costs before promoting this form.
5. Apply the reviewed [site policy](../site.yaml) and [delivery role changes](../DELIVERY.md) before publishing the site. Test the final form from the apex, inspect the dashboard and remove the synthetic records. A failed submission must never show a success message.

## Review and remove

Run `python3 -m infra.pilot.review --table "$TABLE"` with the approved Table output and operator session. Only the review dashboard runs in AWS mode. Mark contacts as contacted, interviewed or declined after actual follow-up. Review status changes never send correspondence. A second submission from the same email and role leaves the original unchanged. Verify correction and deletion requests privately. Deleting an entry allows a new submission.

To retire this feature, publish a site without the application form, remove the pilot connection allowance and delete the dedicated stack through CloudFormation. The table is retained deliberately. Track it separately until authorized deletion. Review remaining certificate validation records and the private ZIP without affecting the existing hosted zone, mail, website or trading stack.
