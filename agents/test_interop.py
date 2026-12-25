"""Exercise the standalone buyer against controlled wire responses."""

from argparse import Namespace
import json
import os
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from interop import buyer


def response(data, status=200):
    reply = MagicMock(status=status)
    reply.read.return_value = json.dumps(data).encode()
    reply.getheader.side_effect = lambda name, default=None: {
        "Exchange-Version": "1", "Retry-After": "3",
    }.get(name, default)
    return reply


@patch.dict(os.environ, EXCHANGE_URL="https://gateway.example/api", TOKEN="test-only")
class BuyerTest(unittest.TestCase):
    def setUp(self):
        self.args = Namespace(invoice="demo-01", deadline=30, budget=2, layout=None,
                              message_id=uuid4(), include_result=False)
        self.routes = dict(send="/api/message:send", task="/api/tasks/{job_id}",
                           receipt="/api/jobs/{job_id}/receipt")
        self.meta = {"onboarding": {"buyer": self.routes}}

    @patch("http.client.HTTPSConnection")
    def test_discovery_cannot_redirect_bearer(self, connection):
        self.routes["send"] = "//another.example/api/message:send"
        conn = connection.return_value
        conn.getresponse.return_value = response(self.meta)
        with self.assertRaises(ValueError):
            buyer.trade(self.args)
        self.assertEqual(conn.request.call_count, 1)
        self.assertNotIn("Authorization", conn.request.call_args.args[-1])

    @patch("time.sleep")
    @patch("http.client.HTTPSConnection")
    def test_retries_identical_order_and_rejects_bad_digest(self, connection, sleep):
        conn = connection.return_value
        job = str(uuid4())
        conn.getresponse.side_effect = [
            response(self.meta), response({"retryable": True}, 503),
            response({"task": {"id": job}}),
            response({"metadata": {"outcome": "PAID"}}),
            response({"id": job, "state": "PAID", "unit": "simulated_credits", "sha256": "bad"}),
        ]
        with self.assertRaisesRegex(ValueError, "Receipt mismatch"):
            buyer.trade(self.args)
        sleep.assert_called_once_with(3)
        calls = conn.request.call_args_list
        self.assertEqual(calls[1], calls[2])
        self.assertEqual(json.loads(calls[1].args[2])["message"]["messageId"], str(self.args.message_id))
