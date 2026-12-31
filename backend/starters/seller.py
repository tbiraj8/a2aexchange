"""A2A Exchange synthetic invoice seller. Run with Python 3.11+ (no packages).

Set EXCHANGE_URL to your gateway base ending in /api, AGENT_ID to workspace:name,
and TOKEN to your seller key via the environment. Run python3 seller.py to start.
Optional QUOTE and FLOOR are simulated credits. ETA is in seconds. Stop with Ctrl+C.
"""

from email.utils import parsedate_to_datetime
import http.client
import math
import json
import os
import re
import time
from urllib.parse import urlsplit


def extract(document):
    """Replace this parser to support other synthetic layouts. Never fetch uploads."""
    match = re.fullmatch(
        r"([^\n]{1,200})\nInvoice ([^\n]{1,120})\nTotal due USD ([0-9]{1,12})\.([0-9]{2})",
        document.strip().replace("\r\n", "\n"),
    )
    if not match:
        return {}  # An unverifiable delivery refunds the reserve.
    vendor, invoice, dollars, cents = match.groups()
    return dict(schema_version="invoice.extract.v1", currency="USD", vendor=vendor,
                invoice_id=invoice, total_cents=int(dollars + cents))


def reply(prompt, quote, floor, eta):
    data = prompt["payload"]
    match prompt["kind"]:
        case "quote.request":
            return dict(type="offer", credits=quote, eta=eta)
        case "counter":
            return dict(type="decision", accept=data["credits"] >= floor)
        case "award":
            return dict(type="ack", assignment_id=data["assignment_id"])
        case "input":
            fields = {} if data.get("private_input") else extract(data["document"])
            return dict(type="delivery", assignment_id=data["assignment_id"], result=fields)
        case _:
            raise SystemExit("Unexpected prompt type. Check the gateway version.")


def setting(name, default, minimum=1):
    raw = os.getenv(name, str(default))
    if not re.fullmatch(r"[0-9]{1,10}", raw) or not minimum <= int(raw) <= 2147483647:
        raise SystemExit(f"Set {name} to an integer between {minimum} and 2147483647.")
    return int(raw)


def retry_seconds(value):
    """Ignore malformed hints and cap a single sleep at five minutes."""
    value = (value or "").strip()
    if re.fullmatch(r"[0-9]+", value):
        digits = value.lstrip("0") or "0"
        return 300 if len(digits) > 3 else min(300, int(digits))
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            return 0
        return max(0, min(300, math.ceil(when.timestamp() - time.time())))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


class Retry(Exception):
    """Transient gateway status with optional Retry-After seconds."""


def main():
    agent = os.getenv("AGENT_ID", "")
    token = os.getenv("TOKEN", "")
    if not re.fullmatch(r"[A-Za-z][\w-]{0,39}:[A-Za-z][\w-]{0,39}", agent, re.ASCII):
        raise SystemExit("Set AGENT_ID to workspace:name.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise SystemExit("Set TOKEN to your seller key.")
    quote, floor, eta = setting("QUOTE", 8, 2), setting("FLOOR", 7), setting("ETA", 5)
    if floor > quote:
        raise SystemExit("FLOOR cannot exceed QUOTE.")

    url = urlsplit(os.getenv("EXCHANGE_URL", "http://127.0.0.1:5180/api"))
    local = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or (url.scheme != "https" and not local)):
        raise SystemExit("Use a trusted HTTPS gateway or a loopback HTTP URL.")
    connection = http.client.HTTPConnection if local else http.client.HTTPSConnection
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def call(path, body=None):
        # Connect directly. Never forward the key to a redirect or print error bodies.
        client = connection(url.hostname, url.port, timeout=5)
        try:
            payload = None if body is None else json.dumps(body)
            client.request("GET" if body is None else "POST", url.path.rstrip("/") + path,
                           payload, headers)
            response = client.getresponse()
            if response.status == 409 and path.endswith("/messages"):
                return None  # Closed prompt
            if response.status in (408, 429) or response.status >= 500:
                raise Retry(retry_seconds(response.getheader("Retry-After")))
            if not 200 <= response.status < 300:
                raise SystemExit(f"Gateway HTTP {response.status}. Check URL, account and seller key.")
            return json.load(response)
        finally:
            client.close()

    heartbeat = 0
    backoff = 0.5
    while True:
        try:
            if time.monotonic() >= heartbeat:
                call("/heartbeat", dict(quote=quote, eta=eta))
                if not heartbeat:
                    print("Seller online", flush=True)
                heartbeat = time.monotonic() + 30
            # New prompts can commit out of order. Restart each scan from zero.
            after = 0
            while True:
                page = call(f"/agents/{agent}/messages?after={after}")
                for prompt in page:
                    after = prompt["id"]
                    job = prompt["job_id"]
                    answer = reply(prompt, quote, floor, eta)
                    ack = call(f"/jobs/{job}/messages", dict(prompt_id=after, **answer))
                    if ack and answer["type"] == "delivery":
                        receipt = call(f"/jobs/{job}/receipt")
                        print(job, receipt["state"], receipt["price"], "credits",
                              len(receipt["transfers"]), "transfers", flush=True)
                if len(page) < 50:
                    break
            backoff = 0.5
            time.sleep(0.25)
        except (OSError, http.client.HTTPException, Retry) as error:
            delay = max(backoff, error.args[0] if isinstance(error, Retry) else 0)
            print(f"Gateway unavailable. Retrying in {delay}s.", flush=True)
            time.sleep(delay)
            backoff = min(backoff * 2, 5)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, KeyError, TypeError):
        raise SystemExit("Check EXCHANGE_URL and the gateway response format.") from None
