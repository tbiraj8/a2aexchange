"""Standalone Python 3.10+ buyer. Copy this file alone and supply EXCHANGE_URL and TOKEN."""

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID


def trade(args):
    url = urlsplit(os.environ["EXCHANGE_URL"])
    token = os.environ["TOKEN"]
    if (not url.hostname or url.username is not None or url.query or url.fragment or not token
            or not (url.scheme == "https" or (url.scheme == "http" and url.hostname == "127.0.0.1"))):
        raise ValueError("Use an HTTPS gateway or local loopback")
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    base = url.path.rstrip("/")
    end = time.monotonic() + args.deadline + 15

    def call(path, body=None, public=False):
        # Discovery may supply paths, never a different origin or a redirect destination.
        if (not path.startswith(base + "/") or "//" in path or ".." in path
                or not re.fullmatch(r"/[a-zA-Z0-9_./:-]+", path)):
            raise ValueError("Unexpected endpoint")
        headers = {"Exchange-Version": "1", "A2A-Version": "1.0"}
        if not public:
            headers["Authorization"] = "Bearer " + token
        if body is not None:
            headers["Content-Type"] = "application/a2a+json"
        for attempt in range(4):
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            conn = connection(url.hostname, url.port, timeout=min(remaining, 10))
            delay = 2 ** attempt
            try:
                conn.request("GET" if body is None else "POST", path,
                             None if body is None else json.dumps(body), headers)
                response = conn.getresponse()
                if response.getheader("Exchange-Version") != "1":
                    raise ValueError("Unexpected version")
                data = json.loads(response.read(1_000_000))
                if response.status in (200, 201):
                    return data
                if response.status not in (429, 503) or data.get("retryable") is not True:
                    raise SystemExit(f"HTTP {response.status} {data.get('code')} {data.get('correlation_id')}")
                delay = max(delay, int(response.getheader("Retry-After", "1")))
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            if attempt == 3 or time.monotonic() + delay >= end:
                break
            time.sleep(delay)
        raise SystemExit("No confirmation. Reuse the same message ID and inputs to check the trade.")

    info = call(base + "/.well-known/marketplace.json", public=True)
    routes = info["onboarding"]["buyer"]
    order = dict(invoice_id=args.invoice, budget=args.budget, deadline_seconds=args.deadline)
    limit = getattr(args, "max_attempts", 1)
    if limit > 1:
        order["max_attempts"] = limit
    if args.layout:
        if info["workspace"]["routing_history"]["optional_group"] != "layout_id":
            raise ValueError("Layout routing unavailable")
        order["layout_id"] = args.layout
    body = dict(message=dict(messageId=str(args.message_id), role="ROLE_USER", parts=[dict(data=order)]),
                configuration=dict(returnImmediately=True))
    job = str(UUID(call(routes["send"], body)["task"]["id"]))
    attempts = []
    while True:
        task = call(routes["task"].replace("{job_id}", job))
        metadata = task["metadata"]
        state = metadata["outcome"]
        if state in ("OPEN", "RESERVED"):
            time.sleep(0.5)
            continue
        if metadata.get("layout_id") != args.layout:
            raise ValueError("Unexpected layout")
        receipt = call(routes["receipt"].replace("{job_id}", job))
        digest = receipt.pop("sha256")
        canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        if (hashlib.sha256(canonical.encode()).hexdigest() != digest or receipt["id"] != job
                or receipt["state"] != state or receipt["unit"] != "simulated_credits"):
            raise ValueError("Receipt mismatch")
        if limit > 1:
            if (metadata["attempt_no"] != len(attempts) + 1 or metadata["max_attempts"] != limit
                    or metadata.get("previous_job") != (attempts[-1] if attempts else None)):
                raise ValueError("Attempt chain mismatch")
            attempts.append(job)
        if not metadata.get("next_job"):
            break
        if limit == 1 or len(attempts) >= limit or state != "REFUNDED":
            raise ValueError("Unexpected retry")
        job = str(UUID(metadata["next_job"]))
    result = dict(job=job, outcome=state, receipt_sha256=digest,
                  seller=receipt["seller"], price=receipt["price"])
    if attempts:
        result["attempts"] = attempts
    if args.include_result and state == "PAID":
        artifact, = task["artifacts"]
        if artifact["artifactId"] != receipt["assignment_id"]:
            raise ValueError("Unexpected assignment")
        result["result"] = artifact["parts"][0]["data"]
    print(json.dumps(result))
    return 0 if state == "PAID" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--message-id", type=UUID, required=True)
    parser.add_argument("--invoice", required=True)
    parser.add_argument("--budget", type=int, required=True)
    parser.add_argument("--deadline", type=int, default=30)
    parser.add_argument("--layout")
    parser.add_argument("--max-attempts", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--include-result", action="store_true", help="Include extracted fields on stdout")
    try:
        sys.exit(trade(parser.parse_args()))
    except (KeyError, TypeError, ValueError, AttributeError):
        sys.exit("Check EXCHANGE_URL, TOKEN, discovery metadata and receipt integrity.")
