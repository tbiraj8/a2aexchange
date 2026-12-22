"""Offline checks for the optional AWS Free Plan lab."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, call, patch

from infra.lab import launch

NOW = datetime(2026, 12, 22, 23, tzinfo=timezone.utc)
ACCOUNT = "123456789012"


class LabTests(unittest.TestCase):
    def test_default_never_opens_aws_session(self):
        with patch("sys.argv", ["launch.py"]), patch.object(launch.boto3, "Session") as aws:
            launch.main()
            aws.assert_not_called()

    def test_only_active_matching_free_account_with_credit_and_time(self):
        plan = dict(accountId=ACCOUNT, accountPlanType="FREE", accountPlanStatus="ACTIVE",
                    accountPlanRemainingCredits=dict(unit="USD", amount=1),
                    accountPlanExpirationDate=NOW + timedelta(days=2))
        launch.check_plan(plan, ACCOUNT, NOW)
        for change in [
            dict(accountId="000000000000"), dict(accountPlanType="PAID"),
            dict(accountPlanStatus="EXPIRED"), dict(accountPlanRemainingCredits=None),
            dict(accountPlanRemainingCredits=dict(unit="USD", amount=None)),
            dict(accountPlanRemainingCredits=dict(unit="USD", amount=0.99)),
            dict(accountPlanExpirationDate=NOW + timedelta(hours=24)),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                launch.check_plan({**plan, **change}, ACCOUNT, NOW)

    def client(self):
        cf = Mock()
        cf.create_stack.side_effect = [{"StackId": "session-id"}, {"StackId": "timer-id"}]
        cf.describe_stacks.return_value = {"Stacks": [{"Outputs": [
            {"OutputKey": "HostArn", "OutputValue": "instance-arn"},
            {"OutputKey": "Address", "OutputValue": "192.0.2.1"},
        ]}]}
        return cf

    def test_timer_targets_only_the_created_stack_and_instance(self):
        cf = self.client()
        launch.launch(cf, "test-key", "192.0.2.2", NOW)
        host, timer = cf.create_stack.call_args_list
        self.assertIn(dict(ParameterKey="Operator", ParameterValue="192.0.2.2/32"),
                      host.kwargs["Parameters"])
        self.assertEqual({v["ParameterKey"]: v["ParameterValue"]
                          for v in timer.kwargs["Parameters"]}, {
            "Session": "session-id", "HostArn": "instance-arn",
            "Expires": "2026-12-23T03:00:00",
        })
        cf.delete_stack.assert_not_called()

    def test_timer_failure_immediately_requests_lab_deletion(self):
        cf = self.client()
        cf.get_waiter.return_value.wait.side_effect = [None, RuntimeError("timer unavailable")]
        with self.assertRaises(RuntimeError):
            launch.launch(cf, "test-key", "192.0.2.2", NOW)
        self.assertEqual(cf.delete_stack.call_args_list, [
            call(StackName="session-id"), call(StackName="timer-id"),
        ])

    def test_interrupted_wait_preserves_error_and_attempts_both_deletions(self):
        cf = self.client()
        cf.get_waiter.return_value.wait.side_effect = [None, KeyboardInterrupt()]
        cf.delete_stack.side_effect = [RuntimeError("session busy"), None]
        with self.assertRaises(KeyboardInterrupt):
            launch.launch(cf, "test-key", "192.0.2.2", NOW)
        self.assertEqual(cf.delete_stack.call_args_list, [
            call(StackName="session-id"), call(StackName="timer-id"),
        ])

    def test_failed_timer_creation_only_deletes_existing_session(self):
        cf = self.client()
        cf.create_stack.side_effect = [{"StackId": "session-id"}, RuntimeError("creation failed")]
        with self.assertRaisesRegex(RuntimeError, "creation failed"):
            launch.launch(cf, "test-key", "192.0.2.2", NOW)
        cf.delete_stack.assert_called_once_with(StackName="session-id")
