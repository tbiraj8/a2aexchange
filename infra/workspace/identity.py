"""CloudFormation lifecycle for the dedicated trial pool. No AWS keys on the host."""
import argparse
import getpass
import json
from pathlib import Path
import re
import subprocess

import boto3

REGION = "us-east-1"
NAME = "a2aexchange-identity"
HERE = Path(__file__).resolve().parent
TAG = {"Key": "ManagedBy", "Value": "a2aexchange-workspace-identity"}
ACCOUNTS = {"owner": "preview:owner", "operator": "platform:operator", "buyer": "preview:buyer"}


def load_stack(cfn, arn):
    if not re.fullmatch(r"arn:aws:cloudformation:us-east-1:[0-9]{12}:stack/" + NAME + r"/[0-9a-f-]+", arn):
        raise SystemExit("Supply the exact identity stack ARN")
    stack = cfn.describe_stacks(StackName=arn)["Stacks"][0]
    if stack["StackId"] != arn or TAG not in stack.get("Tags", []):
        raise SystemExit("Unexpected stack ownership")
    return stack


def configuration(stack, idp):
    outputs = {item["OutputKey"]: item["OutputValue"] for item in stack["Outputs"]}
    if outputs.get("AdminsEnrolled") == "no":
        raise SystemExit("Enroll administrators before configuring the workspace")
    pool = outputs["PoolId"]
    policy = idp.describe_user_pool(UserPoolId=pool)["UserPool"]
    mfa = idp.get_user_pool_mfa_config(UserPoolId=pool)
    client = idp.describe_user_pool_client(UserPoolId=pool, ClientId=outputs["ClientId"])["UserPoolClient"]
    if (not policy["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"]
            or policy.get("DeviceConfiguration") or mfa["MfaConfiguration"] != "ON"
            or not mfa.get("SoftwareTokenMfaConfiguration", {}).get("Enabled")
            or client["SupportedIdentityProviders"] != ["COGNITO"]
            or client["AllowedOAuthFlows"] != ["code"] or client.get("ClientSecret")
            or client["CallbackURLs"] != ["https://app.a2aexchange.net/api/auth/callback"]
            or client["LogoutURLs"] != ["https://app.a2aexchange.net/"]):
        raise SystemExit("Unexpected pool or client settings")
    subjects = {}
    for name, account in ACCOUNTS.items():
        if name == "buyer" and "BuyerName" not in outputs:
            continue
        user = idp.admin_get_user(UserPoolId=pool, Username=name)
        if not user["Enabled"]:
            raise SystemExit(f"Disabled {name} account")
        subjects[account] = next(x["Value"] for x in user["UserAttributes"] if x["Name"] == "sub")
    return dict(COGNITO_POOL_ID=pool, COGNITO_CLIENT_ID=outputs["ClientId"],
                COGNITO_DOMAIN=outputs["LoginDomain"], COGNITO_SUBJECTS=json.dumps(subjects))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="Create the pool, optionally inviting users")
    create.add_argument("--invite", action="store_true")
    for action in ("enroll", "configure", "detach", "destroy"):
        actions.add_parser(action).add_argument("--stack-id", required=True)
    args = parser.parse_args()
    cfn = boto3.client("cloudformation", region_name=REGION)
    if args.action in ("create", "enroll"):
        if args.action == "enroll":
            stack = load_stack(cfn, args.stack_id)
            if not any(o["OutputKey"] == "AdminsEnrolled" and o["OutputValue"] == "no"
                       for o in stack.get("Outputs", [])):
                raise SystemExit("Expected a new pool without administrators")
        params = []
        addresses = set()
        for role in (ACCOUNTS if args.action == "enroll" or args.invite else ()):
            optional = " (blank to skip)" if role == "buyer" else ""
            email = getpass.getpass(f"{role} invitation email{optional}: ").strip()
            if not email and optional:
                continue
            if not email or email.casefold() in addresses:
                raise SystemExit("Use distinct owner, operator and optional buyer email addresses")
            addresses.add(email.casefold())
            params.append(dict(ParameterKey=role.title() + "Email", ParameterValue=email))
        if args.action == "enroll":
            cfn.update_stack(StackName=args.stack_id, UsePreviousTemplate=True, Parameters=params)
            cfn.get_waiter("stack_update_complete").wait(StackName=args.stack_id)
            return
        arn = cfn.create_stack(StackName=NAME, Tags=[TAG], Parameters=params,
                               TemplateBody=(HERE / "cognito.yaml").read_text())["StackId"]
        print(arn, flush=True)
        cfn.get_waiter("stack_create_complete").wait(StackName=arn)
        return
    stack = load_stack(cfn, args.stack_id)
    if args.action == "destroy":
        cfn.delete_stack(StackName=args.stack_id)
        cfn.get_waiter("stack_delete_complete").wait(StackName=args.stack_id)
        return
    if args.action == "detach":
        pool = next(x["OutputValue"] for x in stack["Outputs"] if x["OutputKey"] == "PoolId")
        if not re.fullmatch(r"us-east-1_[A-Za-z0-9]+", pool):
            raise SystemExit("Unexpected pool ID")
        subprocess.run(["sh", str(HERE / "ssh.sh"), "bash -se -- " + pool],
                       input=(HERE / "detach.sh").read_text(), text=True, check=True)
        return
    settings = configuration(stack, boto3.client("cognito-idp", region_name=REGION))
    env = "".join(f"{key}='{value}'\n" for key, value in settings.items())
    if any("'" in value or "\n" in value for value in settings.values()):
        raise SystemExit("Invalid identity configuration")
    subprocess.run(["sh", str(HERE / "ssh.sh"),
                    "set -eu; cd exchange; umask 077; tmp=$(mktemp .env.cognito.XXXXXXXX); "
                    'cat > "$tmp"; mv "$tmp" .env.cognito'], input=env, text=True, check=True)


if __name__ == "__main__":
    main()
