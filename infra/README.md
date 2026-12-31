# a2aexchange.net hosting

The [CloudFormation template](site.yaml) owns the static site resources. The [pilot application endpoint](pilot/README.md) has its own stack and data store. Verify that endpoint and the privacy terms before publishing the application form.
The existing domain registration and authoritative Route 53 public zone are
external prerequisites. Do not create another zone, change nameservers or
create resources in the console. The script reads the zone ID at runtime.

```text
a2aexchange.net  →  CloudFront (HTTPS)  →  private S3 bucket
                          │
                   ACM certificate
```

The site stack manages a bucket, its policy, an origin
access control, a distribution, a response headers policy, a certificate
and a conditional Route 53 record group for A and AAAA. This stack manages only the apex. The template uses the [ACM region CloudFront requires](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cnames-and-https-requirements.html)
and [signed S3 origin requests](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html).

The separate [www redirect stack](www.yaml) in us-east-1 uses its own ACM
certificate, CloudFront distribution and IPv4 and IPv6 records. Its viewer
request function redirects to `https://a2aexchange.net` with the path and
query parameters. It needs no read access to the private bucket. Site releases
do not update this stack.

To update the redirect, prepare a CloudFormation change set for
`a2aexchange-www` using the existing `HostedZoneId` and the `Bucket` output
of `a2aexchange-site` as `SiteBucket`. Review the changes before execution.
After deployment, run `sh infra/check-www.sh` to verify HTTP and HTTPS.

The homepage provides developer setup and measured settlement results. The separate /demo page runs the synthetic marketplace in tab memory. Reloading
resets it. It never connects to the shared FastAPI demo, PostgreSQL or the
protocol lab. The [workspace preview](../docs/agent-sandbox.md) uses a separate gateway and stays private under the [closed-trial criteria](../PLAN.md#closed-trial-and-partner-rollout).
No always-on compute, database, load balancer, NAT gateway, custom KMS key
or deployment pipeline is provisioned. Storage, requests and traffic can
still incur charges. Old hashed assets remain for cached clients. Review
storage periodically. Noncurrent object versions expire after seven days.

## Validate locally

Use Node 22, Chrome, Python 3, and optionally CloudFormation Guard. Run
from the repository root. The check command does not require AWS credentials.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install --require-hashes --only-binary=:all: -r infra/requirements.lock
python3 -m pip install --no-index --no-deps -r infra/requirements.txt
python3 -m pip check
npm ci --prefix frontend
sh infra/release.sh check
```

The checks build only public frontend assets, run cfn-lint, enforce a resource
allowlist, scan for common credential patterns, and exercise payment, refund,
expiry and reset under the template's browser security policy. CI uses Guard
3.4.0 to validate the [site](site.guard), [pilot intake](pilot/stack.guard)
and [package bucket](pilot/artifacts.guard). Only a local `check` can skip
these policies when Guard is unavailable. Pattern scans cannot prove that every
secret is absent. Review changes to bundled fixtures and build inputs.
Use only synthetic data in `tests/fixtures/invoices.json`.

## Release with CloudFormation

Use AWS CLI v2 with a temporary SSO or assumed role session in the zone's
account, plus `dig` and `curl`. Verify the target identity and audit logging
before deployment. Keep credentials outside the repository. Never put secrets
in frontend environment variables, templates, parameters or stack outputs.
Check the target stack and region in [the release script](release.sh) before preparing a change set.

1. Run `sh infra/release.sh prepare`. It checks public delegation and existing
   apex records, then prepares a **non-executed** change set. Review its
   resource changes. Execute the reviewed change set and wait for stack
   completion before continuing. ACM may create a DNS validation record.
   The apex stays untouched at this stage.
2. Run `sh infra/release.sh upload`. This publishes only checked build files
   to the stack bucket, with hashed assets first and HTML last. Files are
   release content. Apply the site stack update adding `DistributionId` before the first upload. The uploader rejects a missing, multiline or malformed distribution ID before copying any files. It requests CloudFront invalidation of all mutable routes and waits for completion. It needs CreateInvalidation and GetInvalidation on that distribution. Only CloudFormation provisions infrastructure.
3. Run `sh infra/release.sh publish`. The script compares the CloudFront
   index and all ten extensionless pages and the API contract against the local build before preparing a second change set.
   Review and execute it to enable apex routing. Verify HTTPS, HTTP redirect,
   and a complete browser trade at `https://a2aexchange.net`.
4. For later template revisions use `sh infra/release.sh update` to preserve
   the current routing setting. For content-only releases repeat upload.
   To roll back content, rebuild and upload the previously reviewed revision.

Set `CHANGE_SET_ARN` to the ARN returned by the preparation step. In the same AWS session, inspect the target stack and proposed changes.

```sh
REGION=$(printf '%s' "$CHANGE_SET_ARN" | cut -d: -f4)
aws cloudformation describe-change-set --region "$REGION" --change-set-name "$CHANGE_SET_ARN"
```

After review, set `STACK_ID` to the returned `StackId`. For initial creation run the following commands.

```sh
aws cloudformation execute-change-set --region "$REGION" --change-set-name "$CHANGE_SET_ARN"
aws cloudformation wait stack-create-complete --region "$REGION" --stack-name "$STACK_ID"
```

Use `stack-update-complete` for subsequent updates. The bucket is retained
on replacement or stack deletion. Review the DNS impact before changing
`Publish` or removing the stack. For automated releases, follow the [merge deployment guide](DELIVERY.md).

For participant correspondence, see the separate [SES mail stack](MAIL.md).
