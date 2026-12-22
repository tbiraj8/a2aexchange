"""Exercise boto3 request serialization and waiters without using AWS credentials."""

import unittest
from datetime import datetime, timezone

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.stub import ANY, Stubber
from infra.deploy import deploy_stack

STACK = "a2aexchange-backend"


class StackTests(unittest.TestCase):
    def setUp(self):
        self.client = boto3.client(
            "cloudformation",
            region_name="us-east-1",
            config=Config(signature_version=UNSIGNED),
        )
        self.stub = Stubber(self.client)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)

    def stack(self, status):
        self.stub.add_response(
            "describe_stacks",
            {
                "Stacks": [
                    dict(
                        StackName=STACK,
                        StackStatus=status,
                        CreationTime=datetime.now(timezone.utc),
                        Parameters=[
                            dict(ParameterKey="StoreReceipts", ParameterValue="yes")
                        ],
                    )
                ]
            },
            {"StackName": STACK},
        )

    def test_preserve_database_on_code_change(self):
        self.stack("CREATE_COMPLETE")
        self.stub.add_response(
            "create_change_set",
            {},
            dict(
                StackName=STACK,
                ChangeSetName=ANY,
                ChangeSetType="UPDATE",
                UsePreviousTemplate=True,
                Parameters=[
                    dict(ParameterKey="StoreReceipts", UsePreviousValue=True),
                    dict(ParameterKey="ArtifactKey", ParameterValue="new.zip"),
                ],
            ),
        )
        info = dict(
            Status="CREATE_COMPLETE",
            ExecutionStatus="AVAILABLE",
            Changes=[
                dict(
                    Type="Resource",
                    ResourceChange=dict(
                        Action="Modify",
                        LogicalResourceId="Preview",
                        Replacement="False",
                    ),
                )
            ],
        )
        for _ in range(2):
            self.stub.add_response("describe_change_set", info)
        self.stub.add_response("execute_change_set", {})
        self.stack("UPDATE_COMPLETE")
        deploy_stack(self.client, STACK, None, {"ArtifactKey": "new.zip"}, {"Preview"})
        self.stub.assert_no_pending_responses()

    def test_initial_targeted_deploy_blocked(self):
        self.stub.add_client_error(
            "describe_stacks", "ValidationError", "Stack does not exist"
        )
        with self.assertRaisesRegex(RuntimeError, "initialize"):
            deploy_stack(
                self.client, STACK, None, {"StoreReceipts": "yes"}, {"Receipts"}
            )
        self.stub.assert_no_pending_responses()
