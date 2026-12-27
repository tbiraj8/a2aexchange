"""Reference clients. Only opt-in live sellers load the standalone extractor module."""

import asyncio
from contextlib import closing
import json
import sqlite3
import re
from datetime import datetime, timezone
from decimal import Decimal
import os
import time
from uuid import uuid4

import httpx

URL = os.environ.get("EXCHANGE_URL", "http://gateway:8100")
AGENT = os.getenv("AGENT_ID")


def purchase(client):
    card = client.get("/.well-known/agent-card.json").raise_for_status().json()
    assert any(s["id"] == "invoice.extract.v1" for s in card["skills"])
    interface = card["supportedInterfaces"][0]
    assert interface["url"] == URL and interface["protocolBinding"] == "HTTP+JSON"
    order = {
        "invoice_id": os.getenv("INVOICE", "demo-01"),
        "budget": int(os.getenv("BUDGET", "10")),
        "deadline_seconds": int(os.getenv("DEADLINE", "30")),
    }
    headers = {"A2A-Version": "1.0", "Content-Type": "application/a2a+json"}
    body = {
        "message": {
            "messageId": str(uuid4()),
            "role": "ROLE_USER",
            "parts": [{"data": order, "mediaType": "application/json"}],
        },
        "configuration": {"returnImmediately": True},
    }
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


def accepts_private_input():
    return os.getenv("EXTRACTOR", "recorded") in ("recorded", "ollama") or os.getenv("ALLOW_UPLOADS") == "yes"


def quote_terms(backlog=0):
    quote, eta = int(os.environ["QUOTE"]), int(os.environ["ETA"])
    if os.getenv("DYNAMIC_PRICING") == "yes":
        # Simulated compute cost: one extra credit per five seconds of mean
        # inference time. Count the last eight calls, including failed ones.
        elapsed = 0
        path = os.getenv("SELLER_JOURNAL")
        if path and os.path.isfile(path):
            with closing(sqlite3.connect(path)) as journal:
                if journal.execute("SELECT 1 FROM sqlite_master WHERE name='extraction_metrics'").fetchone():
                    elapsed = int(journal.execute(
                        "SELECT coalesce(avg(elapsed_ms),0) FROM "
                        "(SELECT elapsed_ms FROM extraction_metrics ORDER BY rowid DESC LIMIT 8)"
                    ).fetchone()[0])
        quote += elapsed // 5000 + min(3, backlog)
        eta = max(eta, (elapsed + 999) // 1000 + 1) * (1 + backlog)
    return dict(quote=quote, eta=eta)


def answer(prompt):
    data = prompt["payload"]
    if prompt["kind"] == "quote.request":
        terms = quote_terms(prompt.get("backlog", 0))
        return dict(type="offer", credits=terms["quote"], eta=terms["eta"])
    if prompt["kind"] == "counter":
        return dict(type="decision", accept=data["credits"] >= int(os.environ["FLOOR"]))
    if prompt["kind"] == "award":
        return dict(type="ack", assignment_id=data["assignment_id"])
    if prompt["kind"] != "input":
        raise ValueError("Unknown prompt")
    extractor = os.getenv("EXTRACTOR", "recorded")
    if extractor != "recorded":
        if data.get("private_input") and not accepts_private_input():
            return delivery(data["assignment_id"], {})
        return live_delivery(prompt)
    match = re.fullmatch(
        r"([^\n]{1,200})\nInvoice ([^\n]{1,120})\nTotal due USD ([0-9]{1,12}\.[0-9]{2})",
        data["document"].strip(),
    )
    if not match:
        return delivery(data["assignment_id"], {})
    vendor, invoice, total = match.groups()
    cents = int(Decimal(total) * 100)
    if os.getenv("WRONG_TOTAL") == "1":
        cents += 1
    fields = dict(vendor=vendor, invoice_id=invoice, total_cents=cents)
    return delivery(data["assignment_id"], fields)


def delivery(assignment, fields):
    if fields and AGENT and ":" in AGENT:
        fields = dict(fields, currency="USD", schema_version="invoice.extract.v1")
    return dict(type="delivery", assignment_id=assignment, result=fields)


def live_delivery(prompt):
    from backend.extractors import configure, extract

    provider = configure(os.environ["EXTRACTOR"])
    data = prompt["payload"]
    assignment = data["assignment_id"]
    expiry = datetime.fromisoformat(prompt["expires_at"])

    async def execute(remaining):
        async with httpx.AsyncClient(trust_env=False) as client:
            return await extract(client, provider, data["document"], min(remaining, 60))

    # Commit intent before a potentially billed call. An interrupted attempt
    # with unknown outcome is never automatically charged again.
    journal_path = os.environ["SELLER_JOURNAL"]
    fd = os.open(journal_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    os.chmod(journal_path, 0o600)
    with closing(sqlite3.connect(journal_path)) as journal, journal:
        journal.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, reply TEXT)")
        claimed = journal.execute(
            "INSERT OR IGNORE INTO attempts VALUES (?,NULL)", (assignment,)
        ).rowcount
        journal.commit()
        if not claimed:
            saved = journal.execute(
                "SELECT reply FROM attempts WHERE id=?", (assignment,)
            ).fetchone()[0]
            return json.loads(saved) if saved else None
        remaining = (expiry - datetime.now(timezone.utc)).total_seconds()
        if remaining <= 0:
            return None
        result = asyncio.run(execute(remaining))
        reply = delivery(assignment, result.fields or {})
        # Keep measurements separate from replies so existing journals remain usable.
        # Commit them with the reply. Never store the invoice or provider response here.
        journal.execute("""CREATE TABLE IF NOT EXISTS extraction_metrics (
            assignment_id TEXT PRIMARY KEY, provider TEXT, status TEXT, elapsed_ms INTEGER,
            input_tokens INTEGER, output_tokens INTEGER
        )""")
        journal.execute(
            "INSERT INTO extraction_metrics VALUES (?, ?, ?, ?, ?, ?)",
            (assignment, provider.name, result.status, result.elapsed_ms, *(result.tokens or (None, None))),
        )
        if not data.get("private_input"):
            journal.execute("UPDATE attempts SET reply=? WHERE id=?", (json.dumps(reply), assignment))
        return reply


def poll_messages(client):
    # Restart at zero each sweep to catch earlier IDs committed out of order.
    after = 0
    while True:
        batch = (
            client.get(f"/agents/{AGENT}/messages", params={"after": after})
            .raise_for_status()
            .json()
        )
        start = after
        for prompt in batch:
            if prompt["id"] > after:
                after = prompt["id"]
                if os.getenv("DYNAMIC_PRICING") == "yes" and prompt.get("kind") == "quote.request":
                    prompt["backlog"] = sum(p["kind"] in ("award", "input") for p in batch)
                yield prompt
        if after == start or len(batch) < 50:
            return


def report_processing(client, prompt):
    """Only a closed assignment or a permanent rejection should stop extraction."""
    try:
        with client.stream(
            "POST",
            f"/jobs/{prompt['job_id']}/processing",
            json={"assignment_id": prompt["payload"]["assignment_id"]},
            timeout=0.5,
        ) as response:
            if response.status_code in (404, 409):
                return False
            if response.status_code not in (408, 429) and response.status_code < 500:
                response.raise_for_status()
    except httpx.TransportError:
        pass  # Progress is optional. Do not retry it ahead of delivery.
    return True


def serve(client, max_iterations=None):
    delay = 0.5
    heartbeat_at = 0
    if os.getenv("EXTRACTOR", "recorded") != "recorded":
        from backend.extractors import configure

        if os.environ["EXTRACTOR"] not in ("openai", "gemini", "ollama") or not os.getenv("SELLER_JOURNAL"):
            raise ValueError(
                "Live sellers require openai, gemini or ollama and a persistent SELLER_JOURNAL"
            )
        configure(os.environ["EXTRACTOR"])
    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        iterations += 1
        try:
            if ":" in AGENT and time.monotonic() >= heartbeat_at:
                client.post(
                    "/heartbeat",
                    json=quote_terms(),
                ).raise_for_status()
                heartbeat_at = time.monotonic() + 30
            for prompt in poll_messages(client):
                private_declined = (
                    prompt["kind"] == "input"
                    and prompt["payload"].get("private_input")
                    and not accepts_private_input()
                )
                if prompt["kind"] == "input" and prompt["payload"].get("report_processing") and not private_declined:
                    if not report_processing(client, prompt):
                        continue
                if prompt["kind"] == "input" and prompt["payload"].get("private_input") and not private_declined:
                    data = prompt["payload"]
                    response = client.get(f"/jobs/{prompt['job_id']}/input/{data['assignment_id']}")
                    if response.status_code == 404:
                        continue
                    data["document"] = response.raise_for_status().json()["document"]
                reply = answer(prompt)
                if reply is None:
                    continue
                response = client.post(
                    "/jobs/" + prompt["job_id"] + "/messages",
                    json=dict(prompt_id=prompt["id"], **reply),
                )
                if response.status_code == 409:
                    continue
                response.raise_for_status()
                print(AGENT, prompt["kind"], "→", reply["type"], prompt["job_id"])
                if reply["type"] == "delivery":
                    print(
                        client.get("/jobs/" + prompt["job_id"] + "/receipt")
                        .raise_for_status()
                        .json()
                    )
            delay = 0.5
            time.sleep(0.25)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            if (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code < 500
                and exc.response.status_code != 429
            ):
                raise
            print(AGENT, "gateway request failed", exc, "retrying in", delay)
            time.sleep(delay)
            delay = min(5, delay * 2)


if __name__ == "__main__":
    if not AGENT:
        raise ValueError("Set AGENT_ID")
    with httpx.Client(
        base_url=URL,
        headers={"Authorization": "Bearer " + os.environ["TOKEN"]},
        timeout=5,
        trust_env=False,
    ) as client:
        purchase(client) if AGENT == "buyer" or os.getenv("AGENT_ROLE") == "buyer" else serve(
            client
        )
