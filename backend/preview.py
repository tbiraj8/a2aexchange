"""IAM-only Lambda for a synthetic trade. No access to the local credit ledger."""

import json
import os
from uuid import UUID

from backend.policies import answers, responses, SELLERS, negotiate, verify


def simulate(order):
    invoice = order["invoice_id"]
    budget = order["budget"]
    deadline = order["deadline_seconds"]
    scenario = order.get("scenario", "correct")
    if invoice not in answers() or scenario not in ("correct", "wrong_total", "expired"):
        raise ValueError("Invalid synthetic invoice or scenario")
    if any(type(n) is not int or not 0 < n <= 2147483647 for n in (budget, deadline)):
        raise ValueError("Expected positive integer limits")
    remaining = deadline - int(deadline > 10)
    bids = [
        dict(id=sid, name=name, quote=quote, eta=eta, expired=False)
        for sid, name, quote, eta in SELLERS
    ]
    winner = negotiate(bids, budget, remaining)
    result = dict(state="UNMATCHED", bids=bids, credits=0)
    if not winner:
        return result
    actual = responses()[invoice].copy()
    if scenario == "wrong_total":
        actual["total_cents"] += 1
    late = scenario == "expired" or winner["eta"] >= remaining
    checks = [] if late else verify(answers()[invoice], actual)
    paid = bool(checks) and all(field["ok"] for field in checks)
    result.update(
        state="PAID" if paid else "REFUNDED",
        seller=winner["id"],
        credits=winner["counter"],
        checks=checks,
    )
    return result


def record(table, request_id, order, result):
    # Never store arbitrary input documents or credentials.
    row = {
        "request_id": {"S": request_id},
        "order": {"S": json.dumps(order, sort_keys=True)},
        "result": {"S": json.dumps(result)},
    }
    try:
        table.put_item(
            TableName=os.environ["RECEIPTS"],
            Item=row,
            ConditionExpression="attribute_not_exists(request_id)",
            ReturnValuesOnConditionCheckFailure="ALL_OLD",
        )
    except table.exceptions.ConditionalCheckFailedException as exc:
        original = exc.response["Item"]
        if original["order"] != row["order"]:
            raise ValueError("Request ID reused for another order") from exc
        return json.loads(original["result"]["S"])
    return result


def handler(event, context):
    order = dict(event)
    request_id = str(UUID(order.pop("request_id")))
    if set(order) - {"invoice_id", "budget", "deadline_seconds", "scenario"}:
        raise ValueError("Unexpected request fields")
    order.setdefault("scenario", "correct")
    result = simulate(order)
    if os.getenv("RECEIPTS"):
        import boto3

        result = record(boto3.client("dynamodb"), request_id, order, result)
    return dict(request_id=request_id, simulated=True, **result)
