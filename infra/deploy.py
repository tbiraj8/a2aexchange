"""Deploy only verified component changes from the protected default branch."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request
import uuid
import zipfile

COMPONENTS = {
    "site": ("infra/site.yaml",),
    "frontend": ("frontend/", "tests/fixtures/invoices.json", "evidence/benchmark.json",
                 "agents/interop/buyer.py", "backend/starters/", "LICENSE"),
    "backend": (
        "backend/",
        "agents/",
        "Dockerfile",
        ".dockerignore",
        "compose.yaml",
        "compose.agents.yaml",
        "compose.sandbox.yaml",
        "compose.preview.yaml",
        "compose.release.yaml",
        "tests/fixtures/",
    ),
    "runtime": ("infra/backend.yaml",),
}
TARGETS = {"auto", "all", "frontend", "backend", "infra", "database"}


def fingerprint(paths):
    tree = subprocess.check_output(["git", "ls-tree", "-r", "-z", "HEAD", "--", *paths])
    if not tree:
        raise ValueError(f"Missing tracked paths: {paths}")
    return hashlib.sha256(tree).hexdigest()


def plan(current, saved, target):
    if target not in TARGETS:
        raise ValueError(target)
    changed = {k for k in COMPONENTS if current[k] != saved.get(k)}
    return {
        "auto": changed,
        "all": set(COMPONENTS),
        "frontend": {"frontend"},
        "backend": {"backend"},
        "infra": {"site", "runtime"},
        "database": {"runtime"},
    }[target]


def package(destination):
    files = (
        subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "backend",
                "agents",
                "tests/fixtures",
                "Dockerfile",
                ".dockerignore",
                "compose*.yaml",
            ]
        )
        .decode()
        .split("\0")
    )
    with zipfile.ZipFile(destination, "w") as archive:
        for name in sorted(filter(None, files)):
            path = Path(name)
            if path.is_symlink() or (
                path.name not in {"Dockerfile", ".dockerignore"}
                and path.suffix not in {".py", ".json", ".sql", ".txt", ".yaml", ".sh", ".mjs"}
            ):
                raise ValueError(f"Unexpected backend file: {name}")
            archive.writestr(
                zipfile.ZipInfo(name), path.read_bytes(), zipfile.ZIP_DEFLATED
            )


def review(changes, allowed):
    for row in changes:
        item = row["ResourceChange"]
        if (
            item["LogicalResourceId"] not in allowed
            or item["Action"] not in {"Add", "Modify"}
            or item.get("Replacement", "False") != "False"
        ):
            raise RuntimeError(f"Owner review required for {item['LogicalResourceId']}")


def deploy_stack(cf, stack, template, params, allowed):
    try:
        previous = cf.describe_stacks(StackName=stack)["Stacks"][0]
    except cf.exceptions.ClientError as exc:
        if (
            stack != "a2aexchange-backend"
            or exc.response["Error"]["Code"] != "ValidationError"
            or "does not exist" not in exc.response["Error"]["Message"]
        ):
            raise
        previous = None
    creating = previous is None or previous["StackStatus"] == "REVIEW_IN_PROGRESS"
    if creating and (not template or "ArtifactKey" not in params):
        raise RuntimeError(
            "Run auto or all to initialize the runtime before targeted updates"
        )
    prior = {
        p["ParameterKey"]: p["ParameterValue"]
        for p in (previous or {}).get("Parameters", [])
    }
    if stack == "a2aexchange-site" and prior.get("Publish") != "yes":
        raise RuntimeError("Site must already be published")
    values = [
        dict(ParameterKey=k, UsePreviousValue=True) for k in prior if k not in params
    ]
    values.extend(dict(ParameterKey=k, ParameterValue=v) for k, v in params.items())
    args = dict(StackName=stack, ChangeSetName="release-" + uuid.uuid4().hex)
    source = (
        {"TemplateBody": Path(template).read_text()}
        if template
        else {"UsePreviousTemplate": True}
    )
    cf.create_change_set(
        **args,
        ChangeSetType="CREATE" if creating else "UPDATE",
        **source,
        Parameters=values,
    )
    try:
        cf.get_waiter("change_set_create_complete").wait(
            **args, WaiterConfig={"Delay": 3, "MaxAttempts": 100}
        )
    except Exception:
        info = cf.describe_change_set(**args)
        if info["Status"] == "FAILED" and "didn't contain changes" in info.get(
            "StatusReason", ""
        ):
            cf.delete_change_set(**args)
            return
        raise
    for page in cf.get_paginator("describe_change_set").paginate(**args):
        review(page["Changes"], allowed)
    cf.execute_change_set(**args)
    cf.get_waiter(
        "stack_create_complete" if creating else "stack_update_complete"
    ).wait(StackName=stack, WaiterConfig={"Delay": 10, "MaxAttempts": 150})


def upload(s3, cf, cdn, distribution, folder):
    site = cf.describe_stacks(StackName="a2aexchange-site")["Stacks"][0]
    bucket = next(
        o["OutputValue"] for o in site["Outputs"] if o["OutputKey"] == "Bucket"
    )
    mime = {
        ".js": "text/javascript",
        ".css": "text/css",
        ".woff2": "font/woff2",
        ".svg": "image/svg+xml",
        ".ico": "image/svg+xml",
        ".html": "text/html",
        ".json": "application/json",
    }
    assets = sorted((folder / "assets").iterdir())
    if not assets:
        raise ValueError("Empty build")
    pages = ["demo", "quickstart", "protocol", "about", "security", "how-it-works", "benchmarks",
             "developers", "developer-portal", "api-reference"]
    routes = ["/", "/index.html", "/openapi.json", "/favicon.ico", *("/" + page for page in pages)]
    for path in assets + [folder / "openapi.json", folder / "favicon.ico"] + [folder / f"{page}.html" for page in pages] + [folder / "index.html"]:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid site asset")
        cache = (
            "public,max-age=60"
            if path.suffix in (".html", ".json", ".ico")
            else "public,max-age=31536000,immutable"
        )
        s3.put_object(
            Bucket=bucket,
            Key=path.stem if path.suffix == ".html" and path.stem in pages else path.relative_to(folder).as_posix(),
            Body=path.read_bytes(),
            ContentType=mime[path.suffix],
            CacheControl=cache,
        )
    change = cdn.create_invalidation(
        DistributionId=distribution,
        InvalidationBatch={
            "CallerReference": uuid.uuid4().hex,
            "Paths": {"Quantity": len(routes), "Items": routes},
        },
    )
    cdn.get_waiter("invalidation_completed").wait(
        DistributionId=distribution,
        Id=change["Invalidation"]["Id"],
        WaiterConfig={"Delay": 10, "MaxAttempts": 60},
    )
    for route in routes:
        file = route[1:] + ".html" if route[1:] in pages else route[1:] or "index.html"
        with urllib.request.urlopen("https://a2aexchange.net" + route, timeout=20) as res:
            if res.read() != (folder / file).read_bytes():
                raise RuntimeError(f"Live HTML verification failed for {route}")


def backend(cf, s3, functions, outputs, target, selected):
    params = {}
    template = (
        "infra/backend.yaml" if "runtime" in selected and target != "database" else None
    )
    if "backend" in selected:
        bucket = outputs["ArtifactBucket"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backend.zip"
            package(path)
            key = "backend/" + hashlib.sha256(path.read_bytes()).hexdigest() + ".zip"
            s3.put_object(Bucket=bucket, Key=key, Body=path.read_bytes())
        params.update(
            ArtifactBucket=bucket, ArtifactKey=key, RuntimeRole=outputs["RuntimeRole"]
        )
    if target == "database":
        params["StoreReceipts"] = "yes"
    deploy_stack(
        cf, "a2aexchange-backend", template, params, {"Logs", "Preview", "Receipts"}
    )
    for scenario, expected in [("correct", "PAID"), ("wrong_total", "REFUNDED")]:
        order = dict(
            request_id=str(uuid.uuid4()),
            invoice_id="demo-01",
            budget=10,
            deadline_seconds=30,
            scenario=scenario,
        )
        result = functions.invoke(
            FunctionName="a2aexchange-backend-preview",
            Payload=json.dumps(order).encode(),
        )
        if (
            result.get("FunctionError")
            or json.loads(result["Payload"].read())["state"] != expected
        ):
            raise RuntimeError("Lambda simulation failed")


def release(target, folder):
    import boto3

    session = boto3.Session(region_name="us-east-1")
    cf, s3 = session.client("cloudformation"), session.client("s3")
    stack = cf.describe_stacks(StackName="a2aexchange-delivery")["Stacks"][0]
    outputs = {o["OutputKey"]: o["OutputValue"] for o in stack["Outputs"]}
    if (
        outputs["Digest"]
        != hashlib.sha256(Path("infra/delivery.yaml").read_bytes()).hexdigest()
    ):
        raise RuntimeError(
            "Owner must review and update the delivery stack via infra/bootstrap.py"
        )
    marker = dict(Bucket=outputs["ArtifactBucket"], Key="state/deployed.json")
    try:
        saved = json.loads(s3.get_object(**marker)["Body"].read())
    except s3.exceptions.NoSuchKey:
        saved = {}
    current = {k: fingerprint(paths) for k, paths in COMPONENTS.items()}
    selected = plan(current, saved, target)
    print("Selected components:", sorted(selected), flush=True)

    def success(*keys):
        saved.update({k: current[k] for k in keys})
        s3.put_object(
            **marker,
            Body=json.dumps(saved).encode(),
            Metadata={"commit": os.environ["GITHUB_SHA"]},
        )

    if "site" in selected:
        deploy_stack(
            cf,
            "a2aexchange-site",
            "infra/site.yaml",
            {},
            {"Site", "Headers", "Edge", "OriginAccess"},
        )
        success("site")
    if selected & {"backend", "runtime"}:
        backend(cf, s3, session.client("lambda"), outputs, target, selected)
        if target != "database":
            success(*sorted(selected & {"backend", "runtime"}))
    if "frontend" in selected:
        upload(s3, cf, session.client("cloudfront"), outputs["DistributionId"], folder)
        success("frontend")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=sorted(TARGETS))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    release(args.target, args.folder)
