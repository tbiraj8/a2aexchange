"""Validate production trust and deployment configuration offline."""

import unittest
from unittest.mock import patch

from infra import bootstrap


class ProductionTests(unittest.TestCase):
    @patch.object(bootstrap, "read")
    def test_only_main_branch_can_deploy(self, read):
        policy = {"deployment_branch_policy": {"custom_branch_policies": True}}
        main = {"type": "branch", "name": "main"}
        for rules in [[], [main, main], [dict(main, type="tag")], [dict(main, name="*")]]:
            read.side_effect = [policy, {"total_count": len(rules), "branch_policies": rules}]
            with self.subTest(rules=rules), self.assertRaises(SystemExit):
                bootstrap.verify_environment()
        read.side_effect = [{"deployment_branch_policy": None}]
        with self.assertRaises(SystemExit):
            bootstrap.verify_environment()
        read.side_effect = [policy, {"total_count": 1, "branch_policies": [main]}]
        bootstrap.verify_environment()

    @patch.object(bootstrap, "read")
    def test_aws_roles_share_exact_production_subject(self, read):
        prefix = "repo:tbiraj8@196122970/a2aexchange@1506507495"
        read.side_effect = [
            {"default_branch": "main", "owner": {"id": 196122970}, "id": 1506507495},
            [{"name": "main", "protected": True}],
            {"deployment_branch_policy": {"custom_branch_policies": True}},
            {"total_count": 1, "branch_policies": [{"name": "main", "type": "branch"}]},
            {"use_default": True, "sub_claim_prefix": prefix},
            {"Account": "987654321098"},
            {"ClientIDList": ["sts.amazonaws.com"]},
            {"StackResourceSummaries": [
                {"LogicalResourceId": name, "PhysicalResourceId": name}
                for name in ("Site", "Edge", "Headers", "OriginAccess")
            ]},
        ]
        subject = bootstrap.parameters()["Subject"]
        self.assertEqual(subject, prefix + ":environment:prod")
        self.assertIn(f"token.actions.githubusercontent.com:sub: '{subject}'",
                      (bootstrap.ROOT / "lab/github.yaml").read_text())
