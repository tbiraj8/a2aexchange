"""Read-only AWS checks for the December launch. Never deletes or changes resources."""

import ipaddress
import json
from pathlib import Path
import re
import subprocess

RECORD = Path(__file__).resolve().parents[2] / "private-study/launch-dfe74c1"


def aws(*args):
    return json.loads(subprocess.check_output(
        ["aws", "--region", "us-east-1", "--output", "json", "--no-cli-pager", *args]
    ))


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify():
    stack_id = (RECORD / "stack-id").read_text().strip()
    stack = aws("cloudformation", "describe-stacks", "--stack-name", stack_id)["Stacks"][0]
    name = "a2aexchange-workspace"
    require(stack["StackId"] == stack_id and stack["StackName"] == name, "Unexpected workspace")
    resources = aws("cloudformation", "list-stack-resources", "--stack-name", stack_id)
    actual = {r["LogicalResourceId"]: r["ResourceType"] for r in resources["StackResourceSummaries"]}
    require(actual == {"Host": "AWS::Lightsail::Instance", "Address": "AWS::Lightsail::StaticIp",
                       "AppRecord": "AWS::Route53::RecordSet"}, "Review changed stack inventory")
    operator = next(p["ParameterValue"] for p in stack["Parameters"] if p["ParameterKey"] == "Operator")
    require(ipaddress.IPv4Network(operator).prefixlen == 32, "Expected one operator address")
    host = aws("lightsail", "get-instance", "--instance-name", name)["instance"]
    address = aws("lightsail", "get-static-ip", "--static-ip-name", name + "-ip")["staticIp"]
    require(address["attachedTo"] == name and address["ipAddress"] == host["publicIpAddress"],
            "Unexpected static address attachment")
    ports = host["networking"]["ports"]
    require(len(ports) == 3 and {p["fromPort"] for p in ports} == {22, 80, 443}, "Unexpected ports")
    for port in ports:
        expected = ["0.0.0.0/0"] if port["fromPort"] == 80 else [operator]
        require(port["protocol"] == "tcp" and port["toPort"] == port["fromPort"]
                and port["cidrs"] == expected and not port.get("ipv6Cidrs")
                and not port.get("cidrListAliases"), "Unexpected firewall rule")
    print("Workspace stack and three resources match. SSH and HTTPS limited to the operator IP.")

    site = aws("cloudformation", "describe-stacks", "--stack-name", "a2aexchange-site")["Stacks"][0]
    bucket = next(o["OutputValue"] for o in site["Outputs"] if o["OutputKey"] == "Bucket")
    inventory = aws("s3api", "list-object-versions", "--bucket", bucket)
    current = {v["Key"]: v["VersionId"] for v in inventory["Versions"] if v["IsLatest"]}
    before, first, guides, favicon, final = [
        dict(json.loads((RECORD / filename).read_text()))
        for filename in ("before.json", "after.json", "guides.json", "favicon.json", "developers.json")
    ]
    require(current == final, "Site has changed since launch. Review later deployments before rollback.")
    previous = (RECORD / "previous.html").read_text()
    assets = re.findall(r'(?:href|src)="/(assets/[^"]+)"', previous)
    require(assets and all(key in before and before[key] == current.get(key) for key in assets),
            "Previous homepage dependencies changed")
    changes = [(key, version) for old, new in ((before, first), (first, guides), (guides, favicon), (favicon, final))
               for key, version in new.items() if old.get(key) != version]
    print(f"Site inventory matches. {len(changes)} uploaded versions across "
          f"{len(dict(changes))} keys. Previous homepage assets remain available.")
    print("No AWS resources changed.")


if __name__ == "__main__":
    verify()
