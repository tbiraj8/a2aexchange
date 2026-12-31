"""Verify both privileged roles through local TLS. Never log request or response data."""
import getpass
import json
import re
import subprocess
import sys


def check(role, endpoint, key, assertion):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or not re.fullmatch(r"[A-Za-z0-9_.-]+", assertion):
        raise SystemExit(f"Invalid {role} credential format")
    response = subprocess.run(
        ["curl", "-q", "--silent", "--fail", "--max-time", "10", "--noproxy", "*",
         "--resolve", "app.a2aexchange.net:443:127.0.0.1", "--header", "@-",
         "https://app.a2aexchange.net/api/" + endpoint],
        input=f"Authorization: Bearer {key}\nX-Exchange-MFA: {assertion}\n",
        text=True, stdout=subprocess.PIPE,
    )
    if response.returncode:
        raise SystemExit(f"{role} authentication check failed")
    body = json.loads(response.stdout)
    if (role == "owner" and body.get("role") != role) or (
        role == "operator" and body.get("ok") is not True
    ):
        raise SystemExit(f"{role} readiness check failed")


if __name__ == "__main__":
    if not sys.stdin.isatty():
        raise SystemExit("Run the admin smoke check in a private terminal")
    for role, endpoint in [("owner", "operations"), ("operator", "operator/reconciliation")]:
        check(role, endpoint, getpass.getpass(f"{role} workspace key: "),
              getpass.getpass(f"{role} fresh MFA assertion: "))
