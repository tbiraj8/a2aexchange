"""Exercise the preview through its API in a disposable Compose project."""

from pathlib import Path
import sys
import time
from uuid import uuid4

import httpx

from backend.main import connect

KEYS = Path("/home/app/operator")


def request(path, *, owner=False, method="GET", body=None):
    token = (KEYS / ("owner" if owner else "buyer")).read_text()
    response = httpx.request(
        method,
        "http://127.0.0.1:8000/api" + path,
        headers={"A2A-Version": "1.0", "Authorization": "Bearer " + token},
        json=body,
        trust_env=False,
    )
    return response.raise_for_status().json()


def trade(outcome):
    before = request("/workspace")
    assert before["credits"] == (100 if outcome == "PAID" else 93)
    assert {s["id"] for s in before["sellers"]} == {"preview:Python", "preview:Node"}
    order = {"invoice_id": "demo-01", "budget": 10, "deadline_seconds": 30}
    job = request("/message:send", method="POST", body={
        "message": {"messageId": str(uuid4()), "role": "ROLE_USER", "parts": [{"data": order}]},
        "configuration": {"returnImmediately": True},
    })["task"]["id"]
    deadline = time.monotonic() + 35
    while True:
        task = request("/tasks/" + job)["metadata"]
        if task["outcome"] not in ("OPEN", "RESERVED"):
            break
        assert time.monotonic() < deadline, "Preview trade timed out"
        time.sleep(0.25)
    assert {(b["id"], b["quote"]) for b in task["offers"]} == {
        ("preview:Python", 8), ("preview:Node", 10)
    }
    receipt = request(f"/jobs/{job}/receipt")
    assert receipt["state"] == outcome, receipt["reason"]
    assert receipt["seller"] == "preview:Python" and receipt["price"] == 7
    assert len(receipt["transfers"]) == 2
    timeline = request(f"/operations/jobs/{job}", owner=True)
    assert timeline["processing_at"] is not None
    assert sum("processing" in e["message"] for e in timeline["events"]) == 1
    assert [b["quote"] for b in timeline["bids"]] == [8, 10]
    after = request("/workspace")
    assert (after["credits"], after["held"]) == (93, 0)
    print(f"{outcome} 7 credits, two offers, two transfers, buyer 93, held 0")


def check_restart():
    wallet = request("/workspace")
    assert (wallet["per_job"], wallet["daily"], wallet["credits"], wallet["held"]) == (8, 25, 93, 0)
    activity = request("/workspace/activity")
    assert activity["paid"] == activity["refunded"] == 1
    assert activity["settlement_p95_ms"] > 0
    assert activity["expired"] == activity["refund_due"] == 0
    assert wallet["sellers"] == []
    assert [job["state"] for job in wallet["jobs"]] == ["REFUNDED", "PAID"]
    for job in wallet["jobs"]:
        receipt = request(f"/jobs/{job['id']}/receipt")
        assert receipt["state"] == job["state"] and len(receipt["transfers"]) == 2
    with connect() as db:
        rows = db.execute(
            """SELECT account, paused, revoked, credits FROM principals JOIN accounts
               ON accounts.id=principals.account WHERE workspace='preview'"""
        ).fetchall()
    assert {r["account"]: (r["paused"], r["revoked"], r["credits"]) for r in rows} == {
        "preview:buyer": (False, False, 93), "preview:owner": (False, False, 0),
        "preview:Python": (True, False, 7), "preview:Node": (False, True, 0),
    }
    print("Restart preserved receipts, grant, pause, revocation and all 100 credits.")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "restrict":
        request("/grant", owner=True, method="PUT", body={"per_job": 8, "daily": 25, "sellers": None})
        request("/registry/preview:Python/pause", owner=True, method="POST")
        request("/registry/preview:Node/revoke", owner=True, method="POST")
    elif action == "restart":
        check_restart()
    else:
        trade(action)
