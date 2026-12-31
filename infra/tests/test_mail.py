import io
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml


class MailTests(unittest.TestCase):
    def setUp(self):
        template = yaml.load((Path(__file__).resolve().parents[1] / "mail.yaml").read_text(),
                             Loader=yaml.BaseLoader)
        self.resources = template["Resources"]
        source = self.resources["Forward"]["Properties"]["Code"]["ZipFile"]
        namespace = {}
        exec(compile(source, "mail-handler", "exec"), namespace)
        self.handler = namespace["handler"]
        self.ses, self.s3 = Mock(), Mock()
        self.clients = {"s3": self.s3, "ses": self.ses}
        self.receipt = dict(recipients=["partners@a2aexchange.net"], spamVerdict={"status": "PASS"},
                            virusVerdict={"status": "PASS"}, dmarcVerdict={"status": "PASS"})
        self.mail = dict(source="buyer@example.org", messageId="abc")
        self.event = {"Records": [{"ses": dict(receipt=self.receipt, mail=self.mail)}]}

    def deliver(self, raw=b"Subject: Test\r\n\r\nHello", inbox="owner@example.org"):
        self.s3.get_object.return_value = {"Body": io.BytesIO(raw), "ContentLength": len(raw)}
        with patch.dict(os.environ, BUCKET="bucket", INBOX=inbox), patch(
            "boto3.client", side_effect=self.clients.__getitem__
        ):
            self.handler(self.event, None)

    def test_only_named_envelope_recipients_and_no_initial_mx(self):
        rule = self.resources["Receive"]["Properties"]["Rule"]
        self.assertEqual(set(rule["Recipients"]), {
            "biraj@a2aexchange.net", "partners@a2aexchange.net", "support@a2aexchange.net",
            "admin@a2aexchange.net", "buyer@a2aexchange.net"
        })
        self.assertEqual(self.resources["MailRouting"]["Condition"], "Live")
        self.receipt["recipients"] = ["other@a2aexchange.net"]
        self.deliver(b"To: partners@a2aexchange.net\r\n\r\nhello")
        self.ses.send_email.assert_not_called()

    def test_cognito_invitation_previews_are_text_only(self):
        for name in ("admin", "buyer", "biraj"):
            self.receipt["recipients"] = [name + "@a2aexchange.net"]
            self.deliver(b"From: no-reply@verificationemail.com\r\nContent-Type: text/html\r\n\r\n"
                         b"<p>Welcome<br>Example &amp; test</p><img src='https://example.org'>")
            body = self.ses.send_email.call_args.kwargs["Message"]["Body"]["Text"]["Data"]
            self.assertIn("Welcome\nExample & test", body)
            self.assertNotIn("https://", body)
            self.assertIn(name + "@a2aexchange.net", body)
        self.assertEqual(self.ses.send_email.call_count, 3)

    def test_fixed_destination_ignores_bcc_and_attachments(self):
        self.deliver(b"Subject: Hi\r\nBcc: other@example.org\r\n"
                     b"Content-Type: multipart/mixed; boundary=X\r\n\r\n"
                     b"--X\r\nContent-Type: text/plain\r\n\r\nHello\r\n"
                     b"--X\r\nContent-Disposition: attachment; filename=x.txt\r\n\r\nprivate\r\n--X--")
        self.s3.get_object.assert_called_once_with(Bucket="bucket", Key="mail/abc")
        self.ses.send_email.assert_called_once()
        sent = self.ses.send_email.call_args.kwargs
        self.assertEqual(sent["Destination"], {"ToAddresses": ["owner@example.org"]})
        self.assertNotIn("ReplyToAddresses", sent)
        self.assertIn("Do not reply", sent["Message"]["Body"]["Text"]["Data"])
        self.assertNotIn("private", str(sent))
        self.assertNotIn("other@example.org", str(sent))
        self.assertIn("Hello", sent["Message"]["Body"]["Text"]["Data"])

    def test_scan_failures_and_loops_do_not_forward(self):
        for field in ("spamVerdict", "virusVerdict", "dmarcVerdict"):
            with patch.dict(self.receipt, {field: {"status": "FAIL"}}):
                self.deliver()
        with patch.dict(self.receipt, virusVerdict={}):
            self.deliver()
        for sender in ("", "forward@a2aexchange.net"):
            with patch.dict(self.mail, source=sender):
                self.deliver()
        with self.assertRaises(ValueError):
            self.deliver(inbox="biraj@a2aexchange.net")
        self.s3.get_object.assert_not_called()
        self.ses.send_email.assert_not_called()

    def test_html_only_or_oversize_gets_a_notice(self):
        for raw in (b"Content-Type: text/html\r\n\r\n<script>", b"x" * 2000001):
            self.deliver(raw)
            message = self.ses.send_email.call_args.kwargs["Message"]
            self.assertIn("No text preview", message["Body"]["Text"]["Data"])
            self.assertNotIn("<script>", str(message))
