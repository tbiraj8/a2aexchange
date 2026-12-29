"""Preview one plain-text reply to an original participant email. Offline by default."""

import argparse
from email import policy
from email.parser import BytesHeaderParser
import os
from pathlib import Path
import re
import sys

DOMAIN = "a2aexchange.net"
SENDER = f"biraj@{DOMAIN}"
ALIASES = {SENDER, f"partners@{DOMAIN}", f"support@{DOMAIN}"}
ADDRESS = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def one_address(message, field):
    values = message.get_all(field, [])
    if len(values) != 1 or values[0].defects or len(values[0].addresses) != 1:
        raise ValueError("Expected a single unambiguous address")
    address = values[0].addresses[0].addr_spec
    if not ADDRESS.fullmatch(address):
        raise ValueError("Unsupported address")
    return address


def compose(original, text):
    """Only use the original sender and thread headers. Never copy body or attachments."""
    message = BytesHeaderParser(policy=policy.default).parsebytes(original)
    if message.defects or not any(
        a.addr_spec.lower() in ALIASES for header in message.get_all("To", [])
        for a in header.addresses
    ):
        raise ValueError("Use the original message addressed to a monitored alias")
    sender = one_address(message, "From")
    if sender.lower().endswith("@" + DOMAIN) or (
        "Reply-To" in message and one_address(message, "Reply-To") != sender
    ):
        raise ValueError("Check the original sender before replying")
    if (message.get_all("Auto-Submitted", ["no"]) != ["no"] or "List-Id" in message
            or "List-Unsubscribe" in message):
        raise ValueError("Automated or mailing list message")
    ids = message.get_all("Message-ID", [])
    if len(ids) != 1 or not re.fullmatch(r"<[a-zA-Z0-9._+=-]+@[a-zA-Z0-9.-]+>", ids[0]):
        raise ValueError("Missing or ambiguous thread ID")
    subject = str(message.get("Subject", "")).strip()
    if len(message.get_all("Subject", [])) != 1 or not subject or len(subject) > 180:
        raise ValueError("Invalid subject")
    if not text.strip() or len(text) > 10000 or not subject.isprintable() or any(
        not c.isprintable() and c not in "\n\t" for c in text
    ):
        raise ValueError("Invalid subject or reply text")
    return {
        "FromEmailAddress": SENDER,
        "ReplyToAddresses": [SENDER],
        "Destination": {"ToAddresses": [sender]},
        "Content": {"Simple": {
            "Subject": {"Data": subject if subject.lower().startswith("re:") else "Re: " + subject,
                        "Charset": "UTF-8"},
            "Body": {"Text": {"Data": text.strip(), "Charset": "UTF-8"}},
            "Headers": [{"Name": name, "Value": str(ids[0])} for name in ("In-Reply-To", "References")],
        }},
    }


def check_delivery(client, recipient):
    account = client.get_account()
    reasons = account.get("SuppressionAttributes", {}).get("SuppressedReasons", [])
    if not (account["ProductionAccessEnabled"] and account["SendingEnabled"]
            and {"BOUNCE", "COMPLAINT"}.issubset(reasons)):
        raise ValueError("Production sending and suppression required")
    identity = client.get_email_identity(EmailIdentity=DOMAIN)
    if not identity["VerifiedForSendingStatus"] or identity["DkimAttributes"]["Status"] != "SUCCESS":
        raise ValueError("Sender domain unavailable")
    try:
        client.get_suppressed_destination(EmailAddress=recipient)
    except client.exceptions.NotFoundException:
        return
    raise ValueError("Destination is suppressed")


def deliver(client, request, original):
    recipient, = request["Destination"]["ToAddresses"]
    check_delivery(client, recipient)
    # Exclusive claim before a potentially ambiguous network outcome.
    marker = original.with_name(original.name + ".reply-status")
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as receipt:
        receipt.write("Attempted. Verify delivery before any retry.\n")
        receipt.flush()
        os.fsync(receipt.fileno())
        response = client.send_email(**request)
        receipt.write("SES accepted " + response["MessageId"] + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="Original incoming .eml file, not the preview")
    parser.add_argument("body", type=Path, help="Plain-text response file")
    parser.add_argument("--send", action="store_true", help="Require interactive approval and SES checks")
    args = parser.parse_args(argv)
    try:
        with args.original.open("rb") as stream:
            # Only parse message headers. Reject excessive or incomplete headers.
            raw = stream.read(65536)
            end = re.search(rb"\r?\n\r?\n", raw)
            if end is None:
                raise ValueError("Incomplete original")
        with args.body.open(encoding="utf-8") as stream:
            request = compose(raw[:end.end()], stream.read(10001))
    except (ValueError, OSError, IndexError, RecursionError):
        parser.error("Check original message headers, recipient and plain-text response.")
    recipient, = request["Destination"]["ToAddresses"]
    content = request["Content"]["Simple"]
    print(f"From: {SENDER}\nTo: {recipient}\nSubject: {content['Subject']['Data']}\n")
    print(content["Body"]["Text"]["Data"])
    if not args.send:
        print("\nOffline preview. Nothing sent.", file=sys.stderr)
        return 0
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Sending requires a private interactive terminal.")
    print("\nConfirm this person requested a reply and has not opted out.")
    if input("Type the complete recipient address to send: ") != recipient:
        parser.error("Confirmation did not match. Nothing sent.")
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        client = boto3.client("sesv2", region_name="us-east-1",
                              config=Config(retries={"total_max_attempts": 1}))
        deliver(client, request, args.original)
    except FileExistsError:
        parser.error("A reply was already attempted for this file. Check its receipt.")
    except ValueError as error:
        parser.error(str(error))
    except (OSError, BotoCoreError, ClientError):
        parser.error("Check the local reply status and SES before retrying. Delivery is unconfirmed.")
    print("SES accepted the reply. Check the local receipt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
