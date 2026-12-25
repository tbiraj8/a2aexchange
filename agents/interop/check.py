"""Run only via make beta-test in a disposable local workspace."""

import concurrent.futures
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

PORT = int(os.environ["EXCHANGE_PORT"])
BASE = f"http://127.0.0.1:{PORT}/api"
COMPOSE = ["docker", "compose", "-f", "compose.sandbox.yaml"]
assert os.environ["COMPOSE_PROJECT_NAME"].startswith("a2a-beta-test-")


def call(path, token="", data=None, *, version=True, expected=(200, 201)):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    headers = {"A2A-Version": "1.0", "Content-Type": "application/json"}
    if path == "/message:send":
        headers["Content-Type"] = "application/a2a+json"
    if version:
        headers["Exchange-Version"] = "1"
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        conn.request("GET" if data is None else "POST", "/api" + path,
                     None if data is None else json.dumps(data), headers)
        r = conn.getresponse()
        result = json.load(r)
        assert r.getheader("Exchange-Version") == "1"
        assert r.status in expected, (path, r.status, result.get("code") if isinstance(result, dict) else None)
        return result
    finally:
        conn.close()


def seller(key, exit_after_ack, account="load:go"):
    return subprocess.Popen(
        [sys.argv[1]], cwd=Path(sys.argv[1]).parent,
        env={"EXCHANGE_URL": BASE, "AGENT_ID": account, "TOKEN": key,
             "EXIT_AFTER_ACK": "1" if exit_after_ack else "0"},
    )


def wait_for(fn, seconds=15):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if fn():
            return
        time.sleep(0.25)
    raise RuntimeError("Expected gateway state not observed")


def submit(buyer, number, deadline=30, message_id=None):
    body = {"message": {"messageId": message_id or str(uuid4()), "role": "ROLE_USER", "parts": [{"data": {
        "invoice_id": f"demo-{number % 10 + 1:02d}", "budget": 2, "deadline_seconds": deadline,
    }}]}, "configuration": {"returnImmediately": True}}
    start = time.monotonic()
    job = call("/message:send", buyer, body, version=bool(number % 2))["task"]["id"]
    elapsed = time.monotonic() - start
    assert call("/message:send", buyer, body)["task"]["id"] == job
    return job, round(elapsed * 1000, 2)


def standalone_trade():
    owner = subprocess.check_output(
        COMPOSE + ["exec", "-T", "gateway", "python", "-m", "backend.registry", "partner"], text=True
    ).strip()
    buyer = call("/registry", owner, {"name": "buyer", "role": "buyer"})["token"]
    invite = call("/invitations", owner, {"name": "go"})["invitation"]
    key = call("/invitations/claim", invite, {})["token"]
    call("/registry/partner:go/resume", owner, {})
    process = seller(key, False, "partner:go")
    try:
        wait_for(lambda: call("/directory", buyer))
        command = [sys.executable, "-I", "buyer.py", "--message-id", str(uuid4()),
                   "--invoice", "demo-01", "--budget", "2", "--layout", "standard", "--include-result"]

        def purchase():
            return json.loads(subprocess.check_output(
                command, cwd=Path(sys.argv[1]).parent, timeout=50,
                env={"EXCHANGE_URL": BASE, "TOKEN": buyer},
            ))

        result = purchase()
        assert result["outcome"] == "PAID" and result["seller"] == "partner:go"
        assert isinstance(result["result"]["total_cents"], int)
        assert purchase() == result
        assert call("/workspace", buyer)["credits"] == 99
        assert call("/operations/reconciliation", owner)["ok"]
        print("Isolated Python buyer and Go seller verified one paid receipt across client restart.")
    finally:
        process.terminate()
        process.wait()


def run():
    owner = subprocess.check_output(
        COMPOSE + ["exec", "-T", "gateway", "python", "-m", "backend.registry", "load"], text=True
    ).strip()
    buyer = call("/registry", owner, {"name": "buyer", "role": "buyer"})["token"]
    invitation = call("/invitations", owner, {"name": "go", "capacity": 10})["invitation"]
    key = call("/invitations/claim", invitation, {})["token"]
    assert call("/invitations/claim", invitation, {}, expected=(401,))["code"] == "authentication_required"
    assert not call("/directory", buyer)
    call("/registry/load:go/resume", owner, {})
    # Leave a real acknowledged assignment outstanding across downtime.
    subprocess.run(COMPOSE + ["stop", "worker"], check=True)
    first = seller(key, True)
    try:
        wait_for(lambda: call("/directory", buyer))
        interrupted = str(uuid4())
        expired, _ = submit(buyer, 0, 5, interrupted)
        assert first.wait(timeout=8) == 0
        assert call("/workspace", buyer)["held"] == 1
    finally:
        first.terminate()
        first.wait()
    time.sleep(5)
    subprocess.run(COMPOSE + ["restart", "db"], check=True)
    subprocess.run(COMPOSE + ["up", "-d", "--no-build", "--wait", "worker"], check=True)
    wait_for(lambda: call(f"/jobs/{expired}/receipt", buyer)["state"] == "REFUNDED")
    assert submit(buyer, 0, 5, interrupted)[0] == expired
    receipt = call(f"/jobs/{expired}/receipt", buyer)
    assert receipt["state"] == "REFUNDED" and len(receipt["transfers"]) == 2
    print(json.dumps(dict(recovery=["submitted", "acknowledged", "database_restart",
                                    "worker_restart", "replayed", receipt["state"]],
                          transfers=receipt["transfers"], receipt_sha256=receipt["sha256"])))
    assert call("/workspace", buyer)["credits"] == 100

    active = seller(key, False)
    timings = {}
    started = time.monotonic()
    try:
        with concurrent.futures.ThreadPoolExecutor(10) as pool:
            for offset in range(0, 100, 10):
                timings.update(pool.map(lambda i: submit(buyer, i), range(offset, offset + 10)))
                wait_for(lambda: call("/workspace/activity", buyer)["active_jobs"] == 0, 35)
    finally:
        active.terminate()
        active.wait()
    elapsed = time.monotonic() - started
    report = call("/operations/statement", owner)
    assert (report["available_credits"], report["held_credits"]) == (0, 0)
    assert report["reconciled"] and len(timings) == 100
    rows = report["movements"]
    assert len(rows) == 202
    for job in [expired, *timings]:
        reserve, settle = [r for r in rows if r["job_id"] == job]
        assert reserve["phase"] == "RESERVE" and settle["phase"] == "SETTLE"
        assert reserve["amount"] == settle["amount"] == 1
        assert settle["destination"] == ("load:buyer" if job == expired else "load:go")
    assert call("/operations/reconciliation", owner)["ok"]
    print(json.dumps(dict(jobs=100, concurrency=10, replays=100, paid=100, recovery_refunds=1,
                          transfers=len(rows), held=0, seconds=round(elapsed, 2),
                          submission_p95_ms=sorted(timings.values())[94], reconciled=True)))


if __name__ == "__main__":
    standalone_trade()
    run()
