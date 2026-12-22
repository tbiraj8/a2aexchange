"""Standalone local reference clients. No application imports, fixtures or database."""
from decimal import Decimal
import os
import time
from uuid import uuid4

import httpx

URL = os.environ.get("EXCHANGE_URL", "http://gateway:8100")
AGENT = os.environ["AGENT_ID"]


def purchase(client):
    card = client.get("/.well-known/agent-card.json").raise_for_status().json()
    assert any(s["id"] == "invoice.extract.v1" for s in card["skills"])
    interface = card["supportedInterfaces"][0]
    assert interface["url"] == URL and interface["protocolBinding"] == "HTTP+JSON"
    order = {"invoice_id": os.getenv("INVOICE", "demo-01"),
             "budget": int(os.getenv("BUDGET", "10")),
             "deadline_seconds": int(os.getenv("DEADLINE", "30"))}
    headers = {"A2A-Version": "1.0", "Content-Type": "application/a2a+json"}
    body = {"message": {"messageId": str(uuid4()), "role": "ROLE_USER",
                        "parts": [{"data": order, "mediaType": "application/json"}]}, "configuration": {"returnImmediately": True}}
    for attempt in range(3):
        try:
            response = client.post("/message:send", headers=headers, json=body)
            task = response.raise_for_status().json()["task"]
            break
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(0.5)
    jid = task["id"]
    print("Submitted", jid, order)
    stop = time.monotonic() + order["deadline_seconds"] + 10
    while task["status"]["state"] in ("TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"):
        if time.monotonic() > stop:
            raise TimeoutError(jid)
        time.sleep(0.5)
        task = client.get("/tasks/" + jid, headers=headers).raise_for_status().json()
    print("Result", task)
    receipt = client.get(f"/jobs/{jid}/receipt").raise_for_status().json()
    print("Receipt", receipt)
    assert receipt["state"] == os.getenv("EXPECT", "PAID")
    if receipt["state"] in ("PAID", "REFUNDED"):
        assert len(receipt["transfers"]) == 2


def answer(prompt):
    data = prompt["payload"]
    if prompt["kind"] == "quote.request":
        return dict(type="offer", credits=int(os.environ["QUOTE"]), eta=int(os.environ["ETA"]))
    if prompt["kind"] == "counter":
        return dict(type="decision", accept=data["credits"] >= int(os.environ["FLOOR"]))
    if prompt["kind"] == "award":
        return dict(type="ack", assignment_id=data["assignment_id"])
    if prompt["kind"] != "input":
        raise ValueError("Unknown prompt")
    vendor, invoice, total = data["document"].splitlines()
    cents = int(Decimal(total.removeprefix("Total due USD ")) * 100)
    if os.getenv("WRONG_TOTAL") == "1":
        cents += 1
    return dict(type="delivery", assignment_id=data["assignment_id"],
                result=dict(vendor=vendor, invoice_id=invoice.removeprefix("Invoice "),
                            total_cents=cents))


def poll_messages(client, page_size=50):
    after = 0
    while True:
        batch = client.get(
            f"/agents/{AGENT}/messages", params={"after": after}
        ).raise_for_status().json()
        for prompt in batch:
            if prompt["id"] > after:
                yield prompt
        if len(batch) < page_size:
            return
        next_after = batch[-1]["id"]
        if next_after <= after:
            return
        after = next_after


def serve(client, max_iterations=None):
    backoff = 0.5
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        iterations += 1
        try:
            for prompt in poll_messages(client):
                reply = answer(prompt)
                print(AGENT, prompt["kind"], "→", reply["type"], prompt["job_id"])
                response = client.post("/jobs/" + prompt["job_id"] + "/messages",
                                       json=dict(prompt_id=prompt["id"], **reply))
                if response.status_code != 409:
                    response.raise_for_status()
                if reply["type"] == "delivery":
                    print(client.get("/jobs/" + prompt["job_id"] + "/receipt").json())
            backoff = 0.5
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise
            print(AGENT, "gateway error", exc.response.status_code, "retrying in", backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 5.0)
            continue
        except httpx.TransportError as exc:
            print(AGENT, "transport error", exc, "retrying in", backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 5.0)
            continue
        time.sleep(0.25)


if __name__ == "__main__":
    with httpx.Client(base_url=URL, headers={"Authorization": "Bearer " + os.environ["TOKEN"]},
                      timeout=5, trust_env=False) as client:
        purchase(client) if AGENT == "buyer" else serve(client)
