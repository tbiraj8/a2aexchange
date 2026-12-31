import json
import time
import unittest
from unittest.mock import patch, Mock

from infra.pilot.intake import application, handler, save, submit, ORIGIN, RETENTION
from infra.pilot.review import Local, dashboard


def body(**fields):
    values = dict(name="Sam", organization="Example", role="buyer", profile="100–999",
                  note="", email="Sam@example.org", consent=True, website="")
    return json.dumps({**values, **fields}).encode()


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.store = Local(":memory:")
        self.addCleanup(self.store.db.close)

    def test_platform_and_finops_need_no_invoice_volume(self):
        for profile in ("AI platform", "FinOps"):
            self.assertEqual(submit(body(profile=profile), self.store.save), 202)

    def test_role_validation_and_consent(self):
        for invalid in ({"role": "seller"}, {"profile": "Scans"}, {"role": "admin"},
                        {"consent": 1}, {"consent": False}, {"name": "  "}, {"note": "a"*301},
                        {"organization": "test\nuser"}, {"website": "spam"}, {"email": "x"},
                        {"status": "approved"}, {"email": ["spam"]}):
            with self.subTest(invalid=invalid):
                self.assertEqual(submit(body(**invalid), self.store.save), 422)
        for raw in (b"null", b"{", b"\xff", b" " * 4097):
            self.assertEqual(submit(raw, self.store.save), 422)
        self.assertEqual(self.store.rows(), [])

    def test_replay_preserves_review_and_allows_distinct_roles(self):
        self.assertEqual(submit(body(), self.store.save), 202)
        first, = self.store.rows()
        self.store.change(first, "interviewed")
        self.assertEqual(submit(body(name="changed", email="sam@example.org"), self.store.save), 202)
        current, = self.store.rows()
        self.assertEqual(current, dict(first, status="interviewed"))
        self.assertEqual(submit(body(role="seller", profile="PDF"), self.store.save), 202)
        self.assertEqual(len(self.store.rows()), 2)
        self.store.change(current, "delete")
        self.assertEqual(self.store.rows()[0]["role"], "seller")

    def test_expired_records_disappear_and_can_be_replaced(self):
        self.store.save(application(body(), int(time.time())-RETENTION))
        self.assertFalse(self.store.rows())
        self.assertEqual(submit(body(), self.store.save), 202)
        self.assertEqual(len(self.store.rows()), 1)

    def test_review_escapes_contact_fields(self):
        page = dashboard([application(body(name="<script>"), 10)], "example")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)

    @patch("infra.pilot.intake.save")
    def test_handler_returns_no_contact_data(self, persist):
        event = dict(headers={"origin": ORIGIN, "content-type": "application/json"},
                     routeKey="POST /applications", body=body().decode())
        for extra, status in ((dict(routeKey="GET /applications"), 403),
                              (dict(headers={}), 403), (dict(isBase64Encoded=True), 415),
                              (dict(body="{}"), 422)):
            self.assertEqual(handler({**event, **extra}, None)["statusCode"], status)
        persist.assert_not_called()
        self.assertEqual(handler(event, None)["statusCode"], 202)
        persist.side_effect = RuntimeError("private")
        result = handler(event, None)
        self.assertEqual(result["statusCode"], 503)
        self.assertEqual(result["body"], "{}")

    @patch.dict("os.environ", {"TABLE": "test"})
    @patch("boto3.resource")
    def test_dynamo_uses_conditional_put(self, resource):
        table = Mock()
        resource.return_value.Table.return_value = table
        class Duplicate(Exception):
            pass
        table.meta.client.exceptions.ConditionalCheckFailedException = Duplicate
        table.put_item.side_effect = Duplicate
        self.assertEqual(submit(body(), save), 202)
        options = table.put_item.call_args.kwargs
        self.assertIn("attribute_not_exists", options["ConditionExpression"])
        self.assertEqual(options["Item"]["expires"] - options["Item"]["created"], RETENTION)
