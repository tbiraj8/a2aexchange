"""Exercise the GitHub prod entrypoint without AWS credentials."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

from infra.lab import budget

ACCOUNT = "987654321098"
ENV = {
    "AWS_ACCOUNT_ID": ACCOUNT,
    "AWS_REGION": "us-east-1",
    "AWS_BUDGET_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/a2aexchange-prod-budget",
    "DEPLOY_ENVIRONMENT": "prod",
    "DOMAIN_NAME": "a2aexchange.net",
    "BILLING_ALERT_EMAIL": "alerts@example.org",
}


def error(message):
    return ClientError({"Error": {"Code": "ValidationError", "Message": message}}, "CloudFormation")


class BudgetTests(unittest.TestCase):
    def setUp(self):
        session = patch.object(budget.boto3, "Session")
        self.session = session.start()
        self.addCleanup(session.stop)
        self.clients = {name: Mock() for name in ["sts", "freetier", "cloudformation"]}
        self.session.return_value.client.side_effect = self.clients.__getitem__
        self.clients["sts"].get_caller_identity.return_value = {"Account": ACCOUNT}
        self.plan = dict(accountId=ACCOUNT, accountPlanType="FREE", accountPlanStatus="ACTIVE",
                         accountPlanRemainingCredits=dict(amount=5, unit="USD"),
                         accountPlanExpirationDate=datetime.now(timezone.utc) + timedelta(days=7))
        self.clients["freetier"].get_account_plan_state.return_value = self.plan
        self.cf = self.clients["cloudformation"]

    def test_missing_or_nonproduction_settings_fail_before_aws(self):
        budget.run("validate", ENV)
        for change in [{k: ""} for k in ENV] + [
            dict(AWS_ACCOUNT_ID="12345678912"), dict(AWS_REGION="us-west-2"),
            dict(DEPLOY_ENVIRONMENT="development"), dict(DOMAIN_NAME="dev.a2aexchange.net"),
            dict(AWS_BUDGET_ROLE_ARN=ENV["AWS_BUDGET_ROLE_ARN"].replace(ACCOUNT, "111111111111")),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                budget.run("budget", {**ENV, **change})
        self.session.assert_not_called()

    def test_check_is_read_only_and_wrong_account_or_paid_plan_blocks_deployment(self):
        budget.run("check", ENV)
        self.session.assert_called_once_with(region_name="us-east-1")
        self.plan["accountPlanType"] = "PAID"
        with self.assertRaisesRegex(ValueError, "Free Plan"):
            budget.run("budget", ENV)
        self.clients["sts"].get_caller_identity.return_value = {"Account": "111111111111"}
        with self.assertRaisesRegex(ValueError, "wrong account"):
            budget.run("budget", ENV)
        self.assertFalse(self.cf.mock_calls)

    def test_budget_receives_email_and_environment_tags(self):
        self.cf.describe_stacks.side_effect = error("Stack with id a2a-lab-budget does not exist")
        budget.run("budget", ENV)
        args = self.cf.create_stack.call_args.kwargs
        self.assertEqual(args["StackName"], "a2a-lab-budget")
        self.assertEqual(args["Parameters"], [
            {"ParameterKey": "Email", "ParameterValue": ENV["BILLING_ALERT_EMAIL"]}
        ])
        self.assertEqual({t["Key"]: t["Value"] for t in args["Tags"]},
                         {"Domain": ENV["DOMAIN_NAME"], "Environment": "prod"})
        self.assertNotIn(ENV["BILLING_ALERT_EMAIL"], args["TemplateBody"])
        self.cf.get_waiter.assert_called_once_with("stack_create_complete")

    def test_budget_rejects_unready_stacks_and_unexpected_execution_roles(self):
        for stack in [
            {"StackStatus": "UPDATE_IN_PROGRESS"},
            {"StackStatus": "CREATE_COMPLETE", "RoleARN": "unexpected"},
        ]:
            with self.subTest(stack=stack), self.assertRaisesRegex(ValueError, "Review"):
                self.cf.describe_stacks.return_value = {"Stacks": [stack]}
                budget.run("budget", ENV)
        self.cf.create_stack.assert_not_called()
        self.cf.update_stack.assert_not_called()

    def test_budget_rerun_and_unrelated_errors(self):
        self.cf.describe_stacks.return_value = {"Stacks": [{"StackStatus": "CREATE_COMPLETE"}]}
        self.cf.update_stack.side_effect = error("No updates are to be performed.")
        budget.run("budget", ENV)
        self.cf.get_waiter.assert_not_called()
        self.cf.update_stack.side_effect = error("Unexpected error")
        with self.assertRaises(ClientError):
            budget.run("budget", ENV)
        self.cf.create_stack.assert_not_called()
