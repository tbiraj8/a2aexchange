import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from botocore.session import Session
from botocore.validate import validate_parameters

from infra.participant_reply import SENDER, compose, deliver, main


ORIGINAL = (
    b"From: Buyer <ap+invoices@example.org>\r\n"
    b"To: partners@a2aexchange.net\r\n"
    b"Subject: Pilot interest - Buyer\r\n"
    b"Message-ID: <123@example.org>\r\n"
    b"Cc: another@example.org\r\n"
    b"Return-Path: <bounce@example.org>\r\n\r\n"
    b"confidential contents"
)


class Missing(Exception):
    pass


class ParticipantReplyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.original = Path(folder.name) / "original.eml"
        self.original.write_bytes(ORIGINAL)
        self.body = Path(folder.name) / "reply.txt"
        self.body.write_text("Thank you for your interest.")
        self.args = [str(self.original), str(self.body)]
        self.client = Mock()
        self.client.exceptions.NotFoundException = Missing
        self.client.get_suppressed_destination.side_effect = Missing()
        self.client.get_account.return_value = {
            "ProductionAccessEnabled": True, "SendingEnabled": True,
            "SuppressionAttributes": {"SuppressedReasons": ["BOUNCE", "COMPLAINT"]},
        }
        self.client.get_email_identity.return_value = {
            "VerifiedForSendingStatus": True, "DkimAttributes": {"Status": "SUCCESS"},
        }
        self.client.send_email.return_value = {"MessageId": "fake-id"}
        self.request = compose(ORIGINAL, "Thank you.")

    def test_request_matches_sesv2_without_contacting_aws(self):
        model = Session().get_service_model("sesv2").operation_model("SendEmail")
        validate_parameters(self.request, model.input_shape)

    def test_preview_offline_and_private(self):
        out = io.StringIO()
        with patch("boto3.client") as aws, redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(main(self.args), 0)
            aws.assert_not_called()
        self.assertIn("From: biraj@a2aexchange.net", out.getvalue())
        self.assertIn("To: ap+invoices@example.org", out.getvalue())
        self.assertIn("Re: Pilot interest - Buyer", out.getvalue())
        self.assertIn("Thank you for your interest.", out.getvalue())
        self.assertEqual(len(list(self.original.parent.iterdir())), 2)

    def test_ambiguous_automated_and_internal_mail_refused(self):
        for field in (
            b"From: other@example.org", b"Reply-To: other@example.org",
            b"Reply-To: a@example.org, b@example.org", b"Message-ID: <other@example.org>",
            b"Auto-Submitted: auto-generated", b"List-Id: test", b"Subject: Another subject",
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                compose(field + b"\r\n" + ORIGINAL, "Reply")
        for original in (
            ORIGINAL.replace(b"ap+invoices@example.org", b"forward@a2aexchange.net"),
            ORIGINAL.replace(b"partners@", b"unknown@"),
            ORIGINAL.replace(b"To: partners@", b"To: other@example.org, partners@"),
            b"To: support@a2aexchange.net\r\n" + ORIGINAL,
            ORIGINAL.replace(b"Message-ID:", b"X-Unrelated:"),
        ):
            with self.assertRaises(ValueError):
                compose(original, "Reply")

    def test_sandbox_pause_missing_suppression_or_bad_dkim_blocks(self):
        for key, value in (("ProductionAccessEnabled", False), ("SendingEnabled", False),
                           ("SuppressionAttributes", {})):
            with patch.dict(self.client.get_account.return_value, {key: value}), self.assertRaises(ValueError):
                deliver(self.client, self.request, self.original)
        self.client.get_email_identity.return_value["DkimAttributes"]["Status"] = "PENDING"
        with self.assertRaises(ValueError):
            deliver(self.client, self.request, self.original)
        self.client.send_email.assert_not_called()

    def test_suppression_or_lookup_failure_blocks(self):
        self.client.get_suppressed_destination.side_effect = None
        with self.assertRaises(ValueError):
            deliver(self.client, self.request, self.original)
        self.client.get_suppressed_destination.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            deliver(self.client, self.request, self.original)
        self.client.send_email.assert_not_called()

    def test_no_noninteractive_or_unconfirmed_send(self):
        for interactive in (False, True):
            with (patch("boto3.client") as aws, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()),
                  patch("sys.stdin.isatty", return_value=interactive),
                  patch("sys.stdout.isatty", return_value=interactive),
                  patch("builtins.input", return_value="other@example.org"),
                  self.assertRaises(SystemExit)):
                main(self.args + ["--send"])
            aws.assert_not_called()

    def test_send_once_to_original_author_only(self):
        deliver(self.client, self.request, self.original)
        with self.assertRaises(FileExistsError):
            deliver(self.client, self.request, self.original)
        self.client.send_email.assert_called_once()
        sent = self.client.send_email.call_args.kwargs
        self.assertEqual(sent["FromEmailAddress"], SENDER)
        self.assertEqual(sent["ReplyToAddresses"], [SENDER])
        self.assertEqual(sent["Destination"], {"ToAddresses": ["ap+invoices@example.org"]})
        self.assertIn({"Name": "In-Reply-To", "Value": "<123@example.org>"},
                      sent["Content"]["Simple"]["Headers"])
        for excluded in ("confidential", "bounce@", "another@"):
            self.assertNotIn(excluded, str(sent))
        marker = self.original.with_name("original.eml.reply-status")
        self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
        self.assertIn("fake-id", marker.read_text())

    def test_timeout_never_causes_automatic_resend(self):
        self.client.send_email.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            deliver(self.client, self.request, self.original)
        with self.assertRaises(FileExistsError):
            deliver(self.client, self.request, self.original)
        self.client.send_email.assert_called_once()
