"""Offline feasibility check for synthetic USD batches. No gateway or ledger access."""

import json
from pathlib import Path


def _index(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected nonempty source records")
    result = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "account", "cents"}:
            raise ValueError("Invalid source schema")
        if not all(isinstance(row[k], str) and row[k].strip() for k in ("id", "account")):
            raise ValueError("Missing identifier")
        if type(row["cents"]) is not int or row["cents"] <= 0 or row["id"] in result:
            raise ValueError("Invalid amount or duplicate identifier")
        result[row["id"]] = row
    return result


def verify_allocation(payments, invoices, proposal):
    """Return the first failed rule or 'accepted'. Invalid buyer inputs stop the study."""
    targets, items = _index(payments), _index(invoices)
    if not isinstance(proposal, dict) or proposal.keys() != targets.keys():
        return "payment_coverage"
    seen = set()
    for payment_id, ids in proposal.items():
        if not isinstance(ids, list) or not ids:
            return "invalid_group"
        payment = targets[payment_id]
        total = 0
        for key in ids:
            if not isinstance(key, str) or key not in items:
                return "unknown_invoice"
            if key in seen:
                return "reused_invoice"
            seen.add(key)
            if items[key]["account"] != payment["account"]:
                return "account_mismatch"
            total += items[key]["cents"]
        if total != payment["cents"]:
            return "amount_mismatch"
    return "accepted" if len(seen) == len(items) else "missing_invoice"


def study():
    fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/allocation.json"
    data = json.loads(fixture.read_text())
    return {
        "source": "synthetic",
        "verifier": "allocation.v1",
        "outcomes": {
            name: verify_allocation(data["payments"], data["invoices"], proposal)
            for name, proposal in data["proposals"].items()
        },
    }


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
