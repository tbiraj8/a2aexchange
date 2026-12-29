# Participant email for a2aexchange.net

The separate [mail stack](mail.yaml) uses the existing public Route 53 zone and SES in us-east-1. It leaves the site stack alone. It has no mailbox login and does not create SMTP credentials. The initial deployment sends an AWS verification link to the supplied inbox and sets up Easy DKIM, a bounce subdomain with SPF and a monitoring-only DMARC policy. The apex MX stays unpublished until the second deployment.

## Before activation

Use an external inbox you control. Check for pre-existing SES identities, active receipt rules, apex MX, bounce, DKIM and DMARC records. Stop on a conflict. The account can have only one active receipt rule set in this region. Do not replace another application's rules. The destination is visible to authorized AWS administrators in SES, IAM and Lambda configuration even though CloudFormation masks the parameter.

Run from the repository root with the AWS CLI. Set INBOX and ZONE in the local shell. Do not check in the address or credentials.

```sh
export AWS_DEFAULT_REGION=us-east-1
aws ses describe-active-receipt-rule-set --query Metadata
aws route53 list-resource-record-sets --hosted-zone-id "$ZONE" --query 'ResourceRecordSets[].[Name,Type]'
aws cloudformation deploy --region us-east-1 --stack-name a2aexchange-mail \
  --template-file infra/mail.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides HostedZoneId="$ZONE" Inbox="$INBOX" PublishMX=no
```

Open the verification link in the destination inbox. Confirm both verification statuses, DKIM and custom MAIL FROM are SUCCESS. Verify the region and active rule set again immediately before activation.

```sh
aws sesv2 get-email-identity --email-identity "$INBOX" --query VerificationStatus
aws sesv2 get-email-identity --email-identity a2aexchange.net \
  --query '[VerificationStatus,DkimAttributes.Status,MailFromAttributes.MailFromDomainStatus]'
aws ses describe-active-receipt-rule-set --query Metadata
```

## Activate

Only proceed when the checks above pass and the active set is empty or already belongs to this stack. CloudFormation creates the set. SES activation is a regional setting.

```sh
aws ses set-active-receipt-rule-set --rule-set-name a2aexchange-mail-inbound
aws ses describe-active-receipt-rule-set --query '[Metadata.Name,Rules[].Recipients]'
```

Confirm the active set is a2aexchange-mail-inbound and the recipients are biraj, partners and support at a2aexchange.net. Then publish the MX.

```sh
aws cloudformation deploy --region us-east-1 --stack-name a2aexchange-mail \
  --template-file infra/mail.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides HostedZoneId="$ZONE" Inbox="$INBOX" PublishMX=yes
dig +short MX a2aexchange.net
```

Expect priority 10 and inbound-smtp.us-east-1.amazonaws.com. Test each address from a separate controlled account with non-sensitive plain text before advertising it. Check delivery, spam folders and reply recipients. Never ask for invoices or credentials by email.

## Operation

SES stores originals, including attachments and filtered mail, in the encrypted private bucket. S3 expiration is scheduled after seven days. It is asynchronous. The destination inbox keeps its own copies under its retention policy. The Lambda sends text previews up to 30,000 characters for messages up to 2 MB. Larger or HTML-only messages get a retrieval notice. Spam or virus checks without a pass, failed DMARC, empty return paths and same-domain envelope senders are skipped. Review delivery failures and missing messages using Lambda errors and the private bucket. Asynchronous retries can duplicate messages.

The forwarding address is forward@a2aexchange.net. Reply-To uses the envelope sender when it is a simple email address. This may be a bounce address. Verify the original contact and your own From address before replying. Ordinary replies can reveal the destination inbox. Branded replies require a separate send-as configuration. The [SES sandbox](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html) restricts sending to verified recipients until AWS approves production access. No unsolicited campaign or production request is part of activation.

[SES charges](https://aws.amazon.com/ses/pricing/) include receiving, message chunks and outgoing previews. S3, Lambda and logs add usage charges. Volume, spam and message size determine the bill. There is no hard dollar cap.

To stop receiving, redeploy with PublishMX=no, allow cached MX answers to expire, then deactivate only if this stack still owns the active set. Use `aws ses set-active-receipt-rule-set` without a name to deactivate. Deactivate before deleting the stack. The retained bucket continues its lifecycle policy.

## Review a branded reply locally

The [participant reply tool](participant_reply.py) handles one requested response at a time. It uses the original message's From address and Message-ID. It ignores the envelope return path, copies no incoming body, attachments or CCs, and sets From and Reply-To to `biraj@a2aexchange.net`. It does not change Gmail settings or grant the site permission to send.

1. Check the sender, the original request and any opt-out or complaint privately. Headers alone cannot prove who wrote a message. Use the reference in a forwarded preview to locate the **original** email in the mail bucket before it expires. Save the original as `original.eml` in a private directory outside the project. A downloaded Gmail forwarding notice has the wrong sender.
2. Write the plain-text reply as `reply.txt` in that directory. Never include credentials or invoice contents. Preview from the repository root in a private terminal. The following command uses the standard library and makes no network requests.

```sh
python3 infra/participant_reply.py /private/path/original.eml /private/path/reply.txt
```

3. Review the recipient, subject and content. The tool refuses multiple or conflicting addresses, messages addressed outside the three aliases, internal senders and common mailing list or automated messages. Inspect unusual mail separately. Do not edit incoming headers to force a match.

Sending is a separate, deliberate action. Only after authorization and SES production approval, an operator with the [infra dependencies](requirements.txt) and temporary AWS credentials can add `--send` and type the entire recipient address at the terminal. The operator needs `ses:GetAccount`, `ses:GetEmailIdentity`, `ses:GetSuppressedDestination` and `ses:SendEmail` in us-east-1. Never reuse or broaden the forwarding Lambda role. The tool checks suppression settings, the recipient suppression list, domain verification and DKIM before attempting delivery.

A private `.reply-status` file beside the original prevents another attempt from the same file path. Keep it with the original. Renaming or copying the input does not carry this protection to another path. If an attempt times out, reconcile it privately before any retry. An SES acceptance ID confirms submission only. Respect the agreed data retention period for downloaded originals, replies and local status files.
