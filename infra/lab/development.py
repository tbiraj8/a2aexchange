"""Validate GitHub environment inputs and manage the development budget only."""

import argparse
import os
import re
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from infra.lab.launch import REGION, ROOT, check_plan

STACK = "a2a-lab-budget"


def validate(env):
    account = env.get("AWS_ACCOUNT_ID", "")
    if not re.fullmatch(r"[0-9]{12}", account) or account in {"000000000000", "123456789012"}:
        raise ValueError("AWS_ACCOUNT_ID must be the actual 12-digit development account")
    expected = {
        "AWS_REGION": REGION,
        "DEPLOY_ENVIRONMENT": "development",
        "DOMAIN_NAME": "dev.a2aexchange.net",
        "AWS_DEPLOY_ROLE_ARN": f"arn:aws:iam::{account}:role/a2aexchange-development-deploy",
    }
    for key, value in expected.items():
        if env.get(key) != value:
            raise ValueError(f"Missing or unexpected development variable {key}")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", env.get("BILLING_ALERT_EMAIL", "")):
        raise ValueError("Set the BILLING_ALERT_EMAIL environment secret")


def deploy(cf, env):
    params = dict(
        StackName=STACK,
        TemplateBody=(ROOT / "budget.yaml").read_text(),
        Parameters=[dict(ParameterKey="Email", ParameterValue=env["BILLING_ALERT_EMAIL"])],
        Tags=[
            dict(Key="Environment", Value=env["DEPLOY_ENVIRONMENT"]),
            dict(Key="Domain", Value=env["DOMAIN_NAME"]),
        ],
    )
    try:
        stack = cf.describe_stacks(StackName=STACK)["Stacks"][0]
    except ClientError as exc:
        error = exc.response["Error"]
        if error["Code"] != "ValidationError" or "does not exist" not in error["Message"]:
            raise
        cf.create_stack(**params, OnFailure="DELETE")
        operation = "create"
    else:
        if stack.get("RoleARN") or stack["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
            raise ValueError("Review the existing budget stack and its execution role")
        try:
            cf.update_stack(**params)
        except ClientError as exc:
            error = exc.response["Error"]
            if error["Code"] == "ValidationError" and error["Message"] == "No updates are to be performed.":
                print("Budget already up to date.")
                return
            raise
        operation = "update"
    cf.get_waiter(f"stack_{operation}_complete").wait(
        StackName=STACK, WaiterConfig={"Delay": 5, "MaxAttempts": 90}
    )
    print("Development budget deployed.")


def run(mode, env):
    validate(env)
    if mode == "validate":
        return
    aws = boto3.Session(region_name=env["AWS_REGION"])
    account = env["AWS_ACCOUNT_ID"]
    if aws.client("sts").get_caller_identity()["Account"] != account:
        raise ValueError("AWS caller is in the wrong account")
    check_plan(aws.client("freetier").get_account_plan_state(), account, datetime.now(timezone.utc))
    print("Development identity and Free Plan checks passed.")
    if mode == "budget":
        deploy(aws.client("cloudformation"), env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["validate", "check", "budget"])
    run(parser.parse_args().mode, os.environ)
