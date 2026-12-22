"""Offline contract checks. Never request AWS credentials."""

import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.preview import handler, record
from infra.deploy import COMPONENTS, backend, plan, review

VECTORS = json.loads(
    (Path(__file__).resolve().parents[2] / "tests/fixtures/contract_vectors.json").read_text()
)


class DeploymentTests(unittest.TestCase):
    def test_first_merge_and_doc_only(self):
        current = dict.fromkeys(COMPONENTS, "v1")
        self.assertEqual(plan(current, {}, "auto"), set(COMPONENTS))
        self.assertEqual(plan(current, current, "auto"), set())

    def test_independent_retry_and_force(self):
        current = dict.fromkeys(COMPONENTS, "v1")
        for name in COMPONENTS:
            saved = dict(current)
            saved[name] = "old"
            self.assertEqual(plan(current, saved, "auto"), {name})
        self.assertEqual(plan(current, {}, "frontend"), {"frontend"})
        self.assertEqual(plan(current, {}, "infra"), {"runtime", "site"})
        self.assertEqual(plan(current, {}, "backend"), {"backend"})
        self.assertEqual(plan(current, {}, "database"), {"runtime"})
        with self.assertRaises(ValueError):
            plan(current, {}, "untrusted")

    def test_refuse_destructive_and_unexpected_changes(self):
        def attempt(logical, action, replacement):
            review(
                [
                    {
                        "ResourceChange": dict(
                            LogicalResourceId=logical,
                            Action=action,
                            Replacement=replacement,
                        )
                    }
                ],
                {"Edge"},
            )

        attempt("Edge", "Modify", "False")
        for case in [
            ("Apex", "Modify", "False"),
            ("Edge", "Remove", "False"),
            ("Edge", "Modify", "Conditional"),
            ("Other", "Add", "False"),
        ]:
            with self.assertRaises(RuntimeError):
                attempt(*case)

    @patch("infra.deploy.package")
    @patch("infra.deploy.deploy_stack")
    def test_manual_database_or_infra_cannot_ship_pending_code(self, deploy, package):
        functions = Mock()
        for target in ["database", "infra"]:
            functions.invoke.side_effect = [
                {"Payload": io.BytesIO(json.dumps(dict(state=s)).encode())}
                for s in ("PAID", "REFUNDED")
            ]
            backend(Mock(), Mock(), functions, {}, target, {"runtime"})
            call = deploy.call_args.args
            self.assertEqual(
                call[2], None if target == "database" else "infra/backend.yaml"
            )
            self.assertEqual(
                call[3], {"StoreReceipts": "yes"} if target == "database" else {}
            )
        package.assert_not_called()


class PreviewTests(unittest.TestCase):
    @patch.dict("os.environ", {"RECEIPTS": ""})
    def test_matching_and_delivery(self):
        for vector in VECTORS["matching_and_settlement"]:
            result = handler(
                dict(
                    request_id=str(uuid4()),
                    invoice_id=vector["invoice_id"],
                    budget=vector["budget"],
                    deadline_seconds=vector["deadline_seconds"],
                    scenario=vector["scenario"],
                ),
                None,
            )
            self.assertEqual(
                (result["state"], result.get("seller"), result["credits"]),
                (
                    vector["expected_state"],
                    vector["expected_seller"],
                    vector["expected_credits"],
                ),
                vector["name"],
            )
            self.assertTrue(result["simulated"])

    @patch.dict("os.environ", {"RECEIPTS": "test"})
    def test_duplicate_receipts(self):
        class Conflict(Exception):
            pass

        table = Mock()
        table.exceptions.ConditionalCheckFailedException = Conflict
        order = {"budget": 10}
        result = {"state": "PAID"}
        self.assertEqual(record(table, "one", order, result), result)
        args = table.put_item.call_args.kwargs
        self.assertEqual(
            args["ConditionExpression"], "attribute_not_exists(request_id)"
        )
        duplicate = Conflict()
        duplicate.response = {"Item": args["Item"]}
        table.put_item.side_effect = duplicate
        self.assertEqual(record(table, "one", order, {"state": "REFUNDED"}), result)
        with self.assertRaises(ValueError):
            record(table, "one", {"budget": 9}, result)

    @patch.dict("os.environ", {"RECEIPTS": "test"})
    def test_omitted_and_explicit_default_scenario_share_receipt(self):
        class Conflict(Exception):
            pass

        items = {}
        table = Mock()
        table.exceptions.ConditionalCheckFailedException = Conflict

        def put_item(**kwargs):
            item = kwargs["Item"]
            key = item["request_id"]["S"]
            if key in items:
                conflict = Conflict()
                conflict.response = {"Item": items[key]}
                raise conflict
            items[key] = item

        table.put_item.side_effect = put_item
        fake_boto3 = Mock()
        fake_boto3.client.return_value = table
        request_id = str(uuid4())
        base = dict(
            request_id=request_id,
            invoice_id="demo-01",
            budget=10,
            deadline_seconds=30,
        )

        with patch.dict("sys.modules", {"boto3": fake_boto3}):
            first = handler(base, None)
            second = handler({**base, "scenario": "correct"}, None)
            self.assertEqual(first, second)
            self.assertEqual(
                json.loads(items[request_id]["order"]["S"])["scenario"], "correct"
            )
            with self.assertRaises(ValueError):
                handler({**base, "scenario": "wrong_total"}, None)
