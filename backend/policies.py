"""Matching and verification shared by the local worker and private Lambda."""

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures"
ANSWERS = json.loads((FIXTURES / "answers.json").read_text())
RESPONSES = json.loads((FIXTURES / "responses.json").read_text())
SELLERS = [
    ("S01", "Budget", 6, 45),
    ("S02", "Standard", 8, 20),
    ("S03", "Priority", 11, 8),
]
FLOORS = {"S01": 5, "S02": 7, "S03": 10}


def ranked(bids, budget, remaining):
    eligible = []
    for bid in bids:
        reasons = []
        if remaining < bid["eta"]:
            reasons.append(f"{bid['eta']}s exceeds time left")
        if bid["quote"] > budget:
            reasons.append(f"Over budget by {bid['quote'] - budget}")
        if bid["expired"]:
            reasons.append("Offer expired")
        bid["reason"] = " · ".join(reasons) or "Eligible"
        if not reasons:
            eligible.append(bid)
    return sorted(eligible, key=lambda b: (b["quote"], b["id"]))


def negotiate(bids, budget, remaining, floors=FLOORS):
    for bid in ranked(bids, budget, remaining):
        bid["counter"] = bid["quote"] - 1
        floor = floors[bid["id"]]
        if bid["counter"] >= floor:
            bid["reason"] = f"Accepted {bid['counter']} · floor {floor}"
            return bid
        bid["reason"] = f"Declined {bid['counter']} · floor {floor}"
    return None


def verify(expected, actual):
    if not isinstance(actual, dict):
        actual = {}
    return [
        {
            "field": key,
            "expected": value,
            "actual": actual.get(key),
            "ok": type(actual.get(key)) is type(value) and actual.get(key) == value,
        }
        for key, value in expected.items()
    ]
