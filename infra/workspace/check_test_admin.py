import os
import socket
import ssl
import subprocess
import sys
import time
from unittest.mock import patch

import httpx
import jwt
from pathlib import Path

if os.environ.get("DISPOSABLE_DB") != "yes":
    raise SystemExit("Use infra/workspace/test.sh")
cert, key = sys.stdin.buffer.read().split(b"END CERTIFICATE-----\n")
context = ssl.create_default_context(cadata=(cert + b"END CERTIFICATE-----\n").decode())
cmd = [sys.executable, "-m", "backend.registry", "platform", "--role", "operator"]
old = subprocess.check_output(cmd, text=True).strip()
new = subprocess.check_output(cmd + ["--rotate"], text=True).strip()
assert new and old and new != old

def auth(token, subject):
    now = int(time.time())
    proof = jwt.encode(dict(iss=os.environ["ADMIN_MFA_ISSUER"], aud=os.environ["ADMIN_MFA_AUDIENCE"],
        sub=subject, auth_time=now, iat=now, exp=now + 300, amr=["mfa"]), key, algorithm="RS256")
    return {"Authorization": "Bearer " + token, "X-Exchange-MFA": proof}

resolve = socket.getaddrinfo


def loopback(host, port, *args, **kwargs):
    return resolve("127.0.0.1", port, *args, **kwargs)


with patch("socket.getaddrinfo", loopback), httpx.Client(
    base_url="https://app.a2aexchange.net/api/", verify=context, trust_env=False
) as api:
    ready = api.get("/ready")
    assert ready.is_success and "content-security-policy" in ready.headers
    assert "strict-transport-security" in ready.headers
    assert ready.headers["referrer-policy"] == "no-referrer"
    assert api.get("/operator/reconciliation", headers=auth(old, "user1")).status_code == 401
    assert api.get("/operator/reconciliation", headers=auth(new, "user1")).json()["ok"]
    overview = api.get("/operator/overview", headers=auth(new, "user1")).json()
    assert overview["reconciled"] and overview["jobs"][0]["state"] == "PAID"
    assert any(a["account"] == "preview:buyer" and a["credits"] == 93 for a in overview["agents"])
    owner = Path("/home/app/operator/owner").read_text().strip()
    assert api.get("/operations", headers=auth(owner, "user2")).json()["role"] == "owner"
