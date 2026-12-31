"""Pilot interview applications only. No trading credentials or ledger access."""

import hashlib
import json
import os
import re
import time
from uuid import uuid4

ORIGIN = "https://a2aexchange.net"
MAX_BYTES = 4096
RETENTION = 90 * 86400
OPTIONS = {
    "buyer": ("AI platform", "FinOps", "Under 100", "100–999", "1,000–9,999", "10,000+"),
    "seller": ("Text", "PDF", "Scans", "Multiple formats"),
}


def application(raw, now):
    if len(raw) > MAX_BYTES:
        raise ValueError
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or set(data) != {
        "role", "name", "email", "organization", "profile", "note", "consent", "website"
    } or data["consent"] is not True or data["website"] != "":
        raise ValueError
    for key, limit in (("name", 80), ("email", 254), ("organization", 120),
                       ("role", 6), ("profile", 32), ("note", 300)):
        value = data[key]
        if not isinstance(value, str) or not value.isprintable() or len(value) > limit:
            raise ValueError
        data[key] = value.strip()
        if not data[key] and key != "note":
            raise ValueError
    if data["profile"] not in OPTIONS.get(data["role"], ()):
        raise ValueError
    email = data["email"].lower()
    if not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email) or ".." in email:
        raise ValueError
    data.pop("website")
    data["email"] = email
    identity = hashlib.sha256(f'{data["role"]}:{email}'.encode()).hexdigest()
    return dict(data, identity=identity, reference=str(uuid4()), status="new",
                created=now, expires=now + RETENTION)


def save(item):
    import boto3

    table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
    try:
        table.put_item(
            Item=item, ConditionExpression="attribute_not_exists(#id) OR #expires <= :now",
            ExpressionAttributeNames={"#id": "identity", "#expires": "expires"},
            ExpressionAttributeValues={":now": item["created"]},
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        # Replays cannot overwrite a review or reveal whether a contact exists.
        pass


def submit(raw, persist):
    try:
        item = application(raw, int(time.time()))
    except (ValueError, RecursionError):
        return 422
    try:
        persist(item)
    except Exception:
        return 503
    return 202


def handler(event, context):
    headers = event.get("headers", {})
    if event.get("routeKey") != "POST /applications" or headers.get("origin") != ORIGIN:
        status = 403
    elif event.get("isBase64Encoded") or headers.get("content-type", "").split(";")[0] != "application/json":
        status = 415
    else:
        status = submit((event.get("body") or "").encode(), save)
    return {"statusCode": status, "headers": {"cache-control": "no-store"}, "body": "{}"}
