"""Plan offline by default. Only create private, disposable AWS Free Plan labs."""

import argparse
from datetime import datetime, timedelta, timezone
from ipaddress import IPv4Address
from pathlib import Path
from uuid import uuid4

import boto3

ROOT = Path(__file__).resolve().parent
REGION = "us-east-1"
DURATION = timedelta(hours=4)


def check_plan(plan, account, now):
    credit = plan.get("accountPlanRemainingCredits") or {}
    if not (
        plan.get("accountId") == account
        and plan.get("accountPlanType") == "FREE"
        and plan.get("accountPlanStatus") == "ACTIVE"
        and credit.get("unit") == "USD"
        and (credit.get("amount") or 0) >= 1
        and plan.get("accountPlanExpirationDate")
        and plan["accountPlanExpirationDate"] > now + timedelta(days=1)
    ):
        raise ValueError("Require matching active AWS Free Plan, $1 credit and over 24 hours left")


def create(cf, name, template, **params):
    return cf.create_stack(
        StackName=name,
        TemplateBody=(ROOT / template).read_text(),
        Parameters=[dict(ParameterKey=k, ParameterValue=v) for k, v in params.items()],
        Capabilities=["CAPABILITY_IAM"] if template == "expiry.yaml" else [],
        OnFailure="DELETE",
        TimeoutInMinutes=15,
    )["StackId"]


def ready(cf, stack):
    cf.get_waiter("stack_create_complete").wait(
        StackName=stack, WaiterConfig={"Delay": 10, "MaxAttempts": 96}
    )


def launch(cf, key, address, now):
    name = "a2a-lab-" + uuid4().hex[:12]
    expires = (now + DURATION).strftime("%Y-%m-%dT%H:%M:%S")
    print(f"Disposable stack {name}. Check deletion at {expires} UTC.", flush=True)
    timer = None
    session = create(cf, name, "session.yaml", KeyName=key, Operator=f"{address}/32")
    try:
        ready(cf, session)
        stack = cf.describe_stacks(StackName=session)["Stacks"][0]
        outputs = {item["OutputKey"]: item["OutputValue"] for item in stack["Outputs"]}
        timer = create(cf, name + "-expiry", "expiry.yaml", Session=session,
                       HostArn=outputs["HostArn"], Expires=expires)
        ready(cf, timer)
    except BaseException:
        for stack_id in (session, timer):
            if stack_id:
                print(f"Setup interrupted. Requesting deletion of {stack_id}. Verify removal.")
                try:
                    cf.delete_stack(StackName=stack_id)
                except Exception as error:
                    print(f"Cleanup failed for {stack_id}. Check CloudFormation. {error}")
        raise
    print(f"LAB={name}\nHOST={outputs['Address']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--account")
    parser.add_argument("--key", help="Existing regional Lightsail SSH key name")
    parser.add_argument("--ip", type=IPv4Address)
    args = parser.parse_args()
    if not args.start:
        print("Offline plan only. No AWS calls. Optional 4h Lightsail lab, 2 GB, SSH /32.")
        return
    if not (args.account and args.key and args.ip and args.ip.is_global and not args.ip.is_multicast):
        parser.error("Provide --account, --key and a public --ip")
    aws = boto3.Session(region_name=REGION)
    now = datetime.now(timezone.utc)
    check_plan(aws.client("freetier").get_account_plan_state(), args.account, now)
    cf = aws.client("cloudformation")
    warning = cf.describe_stacks(StackName="a2a-lab-budget")["Stacks"][0]
    if warning["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        raise ValueError("Install the account budget first")
    lightsail = aws.client("lightsail")
    lightsail.get_key_pair(keyPairName=args.key)
    bundles = lightsail.get_bundles()["bundles"]
    if not any(b["bundleId"] == "small_3_0" and b["price"] <= 12 and b["ramSizeInGb"] == 2
               and b["isActive"] for b in bundles):
        raise ValueError("Expected active 2 GB Lightsail bundle at $12/month or less")
    launch(cf, args.key, args.ip, now)


if __name__ == "__main__":
    main()
