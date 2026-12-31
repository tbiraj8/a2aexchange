import json
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from infra.workspace import identity


class IdentityLifecycle(unittest.TestCase):
    def setUp(self):
        self.arn = f"arn:aws:cloudformation:us-east-1:123456789012:stack/{identity.NAME}/{uuid4()}"
        self.cfn = Mock()
        self.cfn.create_stack.return_value = {"StackId": self.arn}
        self.outputs = dict(PoolId="us-east-1_Test", ClientId="app123",
                            LoginDomain="https://trial.auth.us-east-1.amazoncognito.com")
        self.stack = dict(StackId=self.arn, Tags=[identity.TAG], Outputs=[
            dict(OutputKey=k, OutputValue=v) for k, v in self.outputs.items()
        ])
        self.cfn.describe_stacks.return_value = {"Stacks": [self.stack]}
        self.idp = Mock()
        self.idp.describe_user_pool.return_value = {
            "UserPool": {"AdminCreateUserConfig": {"AllowAdminCreateUserOnly": True}}}
        self.idp.get_user_pool_mfa_config.return_value = {
            "MfaConfiguration": "ON", "SoftwareTokenMfaConfiguration": {"Enabled": True}}
        self.idp.describe_user_pool_client.return_value = {"UserPoolClient": {
            "AllowedOAuthFlows": ["code"], "SupportedIdentityProviders": ["COGNITO"],
            "CallbackURLs": ["https://app.a2aexchange.net/api/auth/callback"],
            "LogoutURLs": ["https://app.a2aexchange.net/"]}}
        self.subjects = {name: str(uuid4()) for name in identity.ACCOUNTS}
        self.idp.admin_get_user.side_effect = lambda Username, UserPoolId: {
            "Enabled": True, "UserAttributes": [{"Name": "sub", "Value": self.subjects[Username]}]}

    def run_cli(self, *args):
        with patch("sys.argv", ["identity.py", *args]), patch.object(
            identity.boto3, "client", side_effect=[self.cfn, self.idp]
        ):
            identity.main()

    def test_creates_only_the_identity_stack_and_waits(self):
        with patch("getpass.getpass", side_effect=["owner@example.org", "ops@example.org", ""]), patch("builtins.print"):
            self.run_cli("create", "--invite")
        request = self.cfn.create_stack.call_args.kwargs
        self.assertEqual(request["Tags"], [identity.TAG])
        self.assertEqual(request["StackName"], identity.NAME)
        self.assertEqual(len(request["Parameters"]), 2)
        self.assertNotIn("AWS::IAM", request["TemplateBody"])
        self.cfn.get_waiter.assert_called_once_with("stack_create_complete")

    def test_create_without_invites_never_requests_recipients(self):
        with patch("getpass.getpass") as prompt, patch("builtins.print"):
            self.run_cli("create")
        prompt.assert_not_called()
        self.assertEqual(self.cfn.create_stack.call_args.kwargs["Parameters"], [])

    def test_enroll_updates_only_an_unenrolled_stack(self):
        self.stack["Outputs"].append(dict(OutputKey="AdminsEnrolled", OutputValue="no"))
        with patch("getpass.getpass", side_effect=["owner@example.org", "ops@example.org", ""]):
            self.run_cli("enroll", "--stack-id", self.arn)
        update = self.cfn.update_stack.call_args.kwargs
        self.assertEqual(update["StackName"], self.arn)
        self.assertTrue(update["UsePreviousTemplate"])
        self.assertEqual(len(update["Parameters"]), 2)
        self.stack["Outputs"][-1]["OutputValue"] = "yes"
        with self.assertRaises(SystemExit):
            self.run_cli("enroll", "--stack-id", self.arn)
        self.cfn.update_stack.assert_called_once()

    def test_rejects_teardown_of_workspace_or_unmanaged_stack(self):
        with self.assertRaises(SystemExit):
            self.run_cli("destroy", "--stack-id", self.arn.replace(identity.NAME, "a2aexchange-workspace"))
        self.stack["Tags"] = []
        with self.assertRaises(SystemExit):
            self.run_cli("destroy", "--stack-id", self.arn)
        self.cfn.delete_stack.assert_not_called()

    @patch("infra.workspace.identity.subprocess.run")
    def test_detach_is_scoped_to_stack_pool_and_does_not_delete_identity(self, run):
        self.run_cli("detach", "--stack-id", self.arn)
        self.assertEqual(run.call_args.args[0][-1], "bash -se -- us-east-1_Test")
        self.cfn.delete_stack.assert_not_called()

    def test_destroy_waits_for_exact_stack_id(self):
        self.run_cli("destroy", "--stack-id", self.arn)
        self.cfn.delete_stack.assert_called_once_with(StackName=self.arn)
        self.cfn.get_waiter.assert_called_once_with("stack_delete_complete")

    def test_maps_only_provisioned_subjects_and_rejects_mfa_drift(self):
        settings = identity.configuration(self.stack, self.idp)
        self.assertEqual(json.loads(settings["COGNITO_SUBJECTS"]), {
            "preview:owner": self.subjects["owner"], "platform:operator": self.subjects["operator"]})
        self.stack["Outputs"].append({"OutputKey": "BuyerName", "OutputValue": "buyer"})
        settings = identity.configuration(self.stack, self.idp)
        self.assertEqual(json.loads(settings["COGNITO_SUBJECTS"])["preview:buyer"], self.subjects["buyer"])
        self.idp.get_user_pool_mfa_config.return_value["MfaConfiguration"] = "OPTIONAL"
        with self.assertRaises(SystemExit):
            identity.configuration(self.stack, self.idp)
