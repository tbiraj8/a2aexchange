"""Owner-only CloudFormation bootstrap. Never executed by GitHub Actions."""

import hashlib
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent
REPO = "tbiraj8/a2aexchange"
STACK = "a2aexchange-delivery"


def read(*args):
    return json.loads(subprocess.check_output(args, text=True))


def verify_environment():
    endpoint = f"repos/{REPO}/environments/prod"
    policy = read("gh", "api", endpoint).get("deployment_branch_policy") or {}
    if not policy.get("custom_branch_policies"):
        sys.exit("Restrict prod deployments to the main branch")
    rules = read("gh", "api", f"{endpoint}/deployment-branch-policies")
    if rules["total_count"] != 1 or len(rules["branch_policies"]) != 1 or not all(
        rule["name"] == "main" and rule["type"] == "branch" for rule in rules["branch_policies"]
    ):
        sys.exit("Only the main branch may deploy to prod")


def parameters():
    repo = read("gh", "api", f"repos/{REPO}")
    branch = repo["default_branch"]
    branches = read("gh", "api", f"repos/{REPO}/branches?per_page=100")
    if branch != "main" or not any(
        b["protected"] and b["name"] == branch for b in branches
    ):
        sys.exit("Review and protect the production branch before enabling delivery")
    verify_environment()
    subject = read("gh", "api", f"repos/{REPO}/actions/oidc/customization/sub")
    expected = f"repo:tbiraj8@{repo['owner']['id']}/a2aexchange@{repo['id']}"
    if not subject.get("use_default") or subject.get("sub_claim_prefix") != expected:
        sys.exit("Unexpected GitHub OIDC subject, review the trust policy")
    account = read("aws", "sts", "get-caller-identity", "--output", "json")["Account"]
    provider = (
        f"arn:aws:iam::{account}:oidc-provider/token.actions.githubusercontent.com"
    )
    oidc = read(
        "aws",
        "iam",
        "get-open-id-connect-provider",
        "--open-id-connect-provider-arn",
        provider,
        "--output",
        "json",
    )
    if "sts.amazonaws.com" not in oidc["ClientIDList"]:
        sys.exit("Missing GitHub audience")
    rows = read(
        "aws",
        "cloudformation",
        "list-stack-resources",
        "--region",
        "us-east-1",
        "--stack-name",
        "a2aexchange-site",
        "--output",
        "json",
    )["StackResourceSummaries"]
    site = {r["LogicalResourceId"]: r["PhysicalResourceId"] for r in rows}
    return dict(
        Subject=f"{expected}:environment:prod",
        SiteBucket=site["Site"],
        Distribution=site["Edge"],
        HeadersId=site["Headers"],
        OriginId=site["OriginAccess"],
        BootstrapDigest=hashlib.sha256(
            (ROOT / "delivery.yaml").read_bytes()
        ).hexdigest(),
    )


if __name__ == "__main__":
    if sys.argv[1:] not in (["plan"], ["connect"]):
        sys.exit("Choose plan or connect")
    params = parameters()
    if sys.argv[1] == "plan":
        subprocess.run(
            [
                "aws",
                "cloudformation",
                "deploy",
                "--region",
                "us-east-1",
                "--stack-name",
                STACK,
                "--template-file",
                str(ROOT / "delivery.yaml"),
                "--capabilities",
                "CAPABILITY_IAM",
                "--no-execute-changeset",
                "--parameter-overrides",
                *[f"{k}={v}" for k, v in params.items()],
            ],
            check=True,
        )
    else:
        stack = read(
            "aws",
            "cloudformation",
            "describe-stacks",
            "--stack-name",
            STACK,
            "--region",
            "us-east-1",
            "--output",
            "json",
        )["Stacks"][0]
        if stack["StackStatus"] not in {
            "CREATE_COMPLETE",
            "UPDATE_COMPLETE",
        } or params != {
            p["ParameterKey"]: p["ParameterValue"] for p in stack["Parameters"]
        }:
            sys.exit("Bootstrap stack not ready or trust settings changed")
        outputs = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
        role = outputs["DeployRole"]
        settings = {
            "AWS_ACCOUNT_ID": role.split(":")[4],
            "AWS_REGION": "us-east-1",
            "AWS_DEPLOY_ROLE_ARN": role,
        }
        for key, value in settings.items():
            subprocess.run(
                ["gh", "variable", "set", key, "--repo", REPO, "--env", "prod", "--body", value],
                check=True,
            )
