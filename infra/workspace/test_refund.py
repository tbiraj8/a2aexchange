"""Run inside the disposable trial gateway via test.sh."""
import os
import sys
from pathlib import Path
from time import sleep
from uuid import uuid4


def credentials(path):
    token = (Path("/home/app") / path).read_text().strip()
    return {"Authorization": "Bearer " + token, "A2A-Version": "1.0"}


if __name__ == "__main__":
    if os.environ.get("DISPOSABLE_DB") != "yes":
        raise SystemExit("Use infra/workspace/test.sh")
    from fastapi.testclient import TestClient
    from backend.gateway import app
    from backend.main import connect

    buyer = credentials("operator/buyer")
    seller = credentials("python/token")
    with TestClient(app, base_url="https://testserver") as api:
        api.post("/heartbeat", headers=seller, json={"quote": 8, "eta": 2}).raise_for_status()
        body = dict(message=dict(role="ROLE_USER", messageId=str(uuid4()), parts=[
            dict(data=dict(budget=10, deadline_seconds=30, invoice_id="demo-01"))
        ]), configuration={"returnImmediately": True})
        result = api.post("/message:send", headers=buyer, json=body)
        result.raise_for_status()
        job = result.json()["task"]["id"]
        for reply in [dict(type="offer", credits=8, eta=2), dict(type="decision", accept=True)]:
            prompt = api.get("/agents/preview:Python/messages", headers=seller).json()[0]
            api.post(f"/jobs/{job}/messages", headers=seller,
                     json=dict(prompt_id=prompt["id"], **reply)).raise_for_status()
        if sys.argv[1] == "payment":
            aid = api.get(f"/jobs/{job}/receipt", headers=seller).json()["assignment_id"]
            delivery = dict(schema_version="invoice.extract.v1", currency="USD",
                            vendor="Maple Wire", invoice_id="INV-1001", total_cents=1734)
            for reply in [dict(type="ack"), dict(type="delivery", result=delivery)]:
                prompt = api.get("/agents/preview:Python/messages", headers=seller).json()[0]
                api.post(f"/jobs/{job}/messages", headers=seller,
                         json=dict(prompt_id=prompt["id"], assignment_id=aid, **reply)).raise_for_status()
            assert api.get(f"/jobs/{job}/receipt", headers=seller).json()["state"] == "PAID"
            assert api.get("/workspace", headers=buyer).json()["credits"] == 93
            sys.exit(0)
        with connect() as db:
            assert db.execute("""UPDATE jobs SET created_at=now()-interval '40 seconds',
                deadline_at=now()-interval '1 second', next_action=now()
                WHERE id=%s AND state='RESERVED'""", (job,)).rowcount == 1
        if sys.argv[1] == "overdue":
            sys.exit(0)
        for attempt in range(50):
            with connect() as db:
                state = db.execute("SELECT state FROM jobs WHERE id=%s", (job,)).fetchone()["state"]
            if state == "REFUNDED":
                break
            sleep(0.2)
        assert state == "REFUNDED"
        assert api.get("/workspace", headers=buyer).json()["credits"] == 93
