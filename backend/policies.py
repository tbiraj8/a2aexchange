"""Matching and verification shared by the local worker and private Lambda."""

from datetime import date
import json
from pathlib import Path
import re
import unicodedata

FIXTURES = Path(__file__).resolve().parents[1] / "tests/fixtures"
ANSWERS = json.loads((FIXTURES / "answers.json").read_text())
RESPONSES = json.loads((FIXTURES / "responses.json").read_text())
SELLERS = [
    ("S01", "Budget", 6, 45),
    ("S02", "Standard", 8, 20),
    ("S03", "Priority", 11, 8),
]
FLOORS = {"S01": 5, "S02": 7, "S03": 10}
VERIFIER_VERSION = "v1"
CANONICALIZATION_VERSION = "canon.v1"
LEGAL_SUFFIXES = frozenset(
    {"llc", "inc", "ltd", "corp", "corporation", "company", "co", "plc", "lp", "llp"}
)
CANONICAL_SUFFIX = {"corporation": "corp", "company": "co"}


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


def _split_vendor(value):
    text = unicodedata.normalize("NFC", value).lower().strip().replace("&", " and ")
    text = re.sub(r"[^\w\s]|_", " ", text)
    tokens = text.split()
    suffixes = []
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        raw_suffix = tokens.pop()
        suffixes.insert(0, CANONICAL_SUFFIX.get(raw_suffix, raw_suffix))
    return " ".join(tokens), suffixes


def canonicalize_vendor(value):
    base, _ = _split_vendor(value)
    return base


def canonicalize_invoice_id(value):
    text = value.strip().upper()
    if text.startswith("#"):
        text = text[1:].strip()
    text = re.sub(r"[\s_-]+", "-", text)
    return text.strip("-")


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


def verify_canonical(expected, actual):
    if not isinstance(actual, dict):
        actual = {}
    checks = []
    for key, exp in expected.items():
        raw = actual.get(key)
        if key == "total_cents":
            is_int = type(raw) is int
            ok = is_int and raw == exp
            reason = (
                "exact integer match"
                if ok
                else ("integer mismatch" if is_int else "invalid type (expected int)")
            )
            checks.append(
                {
                    "field": key,
                    "expected": exp,
                    "actual": raw,
                    "raw_expected": exp,
                    "raw_actual": raw,
                    "ok": ok,
                    "rule_version": "strict_int",
                    "reason": reason,
                }
            )
        elif key in ("vendor", "invoice_id") and isinstance(exp, str):
            norm = (
                canonicalize_vendor if key == "vendor" else canonicalize_invoice_id
            )
            if not isinstance(raw, str):
                checks.append(
                    {
                        "field": key,
                        "expected": exp,
                        "actual": raw,
                        "raw_expected": exp,
                        "raw_actual": raw,
                        "canonical_expected": norm(exp),
                        "canonical_actual": None,
                        "ok": False,
                        "rule_version": CANONICALIZATION_VERSION,
                        "reason": "invalid type (expected str)",
                    }
                )
            else:
                if key == "vendor":
                    canon_exp, exp_suffixes = _split_vendor(exp)
                    canon_act, act_suffixes = _split_vendor(raw)
                    exp_set, act_set = set(exp_suffixes), set(act_suffixes)
                    suffix_conflict = bool(
                        exp_set and act_set and not (exp_set <= act_set or act_set <= exp_set)
                    )
                    ok = canon_exp == canon_act and not suffix_conflict
                    if suffix_conflict:
                        exp_diff = ", ".join(sorted(exp_set - act_set))
                        act_diff = ", ".join(sorted(act_set - exp_set))
                        reason = f"conflicting legal suffix ({exp_diff} vs {act_diff})"
                    else:
                        reason = (
                            "exact match"
                            if raw == exp
                            else (
                                f"canonical match ({CANONICALIZATION_VERSION})"
                                if ok
                                else f"canonical mismatch ({CANONICALIZATION_VERSION})"
                            )
                        )
                else:
                    canon_exp, canon_act = norm(exp), norm(raw)
                    ok = canon_exp == canon_act
                    reason = (
                        "exact match"
                        if raw == exp
                        else (
                            f"canonical match ({CANONICALIZATION_VERSION})"
                            if ok
                            else f"canonical mismatch ({CANONICALIZATION_VERSION})"
                        )
                    )
                checks.append(
                    {
                        "field": key,
                        "expected": exp,
                        "actual": raw,
                        "raw_expected": exp,
                        "raw_actual": raw,
                        "canonical_expected": canon_exp,
                        "canonical_actual": canon_act,
                        "ok": ok,
                        "rule_version": CANONICALIZATION_VERSION,
                        "reason": reason,
                    }
                )
        else:
            ok = type(raw) is type(exp) and raw == exp
            checks.append(
                {
                    "field": key,
                    "expected": exp,
                    "actual": raw,
                    "raw_expected": exp,
                    "raw_actual": raw,
                    "ok": ok,
                    "rule_version": VERIFIER_VERSION,
                    "reason": "exact match" if ok else "value mismatch",
                }
            )
    return checks


def _non_empty_str(value):
    return isinstance(value, str) and bool(value.strip())


def _is_non_negative_int(value):
    return type(value) is int and value >= 0


def verify_invariant(actual):
    if not isinstance(actual, dict):
        return [
            {
                "field": "payload",
                "ok": False,
                "reason": "expected JSON object",
                "verifier_version": VERIFIER_VERSION,
            }
        ]
    checks = []
    for field in ("vendor", "invoice_id"):
        ok = _non_empty_str(actual.get(field))
        checks.append(
            {
                "field": field,
                "actual": actual.get(field),
                "ok": ok,
                "reason": "present" if ok else "must be a non-empty string",
            }
        )
    if "currency" in actual:
        cur = actual["currency"]
        ok = isinstance(cur, str) and bool(re.fullmatch(r"[A-Z]{3}", cur))
        checks.append(
            {
                "field": "currency",
                "actual": cur,
                "ok": ok,
                "reason": "valid ISO 4217 code" if ok else "expected 3 uppercase letters",
            }
        )
    if "issue_date" in actual:
        raw_date = actual["issue_date"]
        ok = False
        if isinstance(raw_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
            try:
                date.fromisoformat(raw_date)
                ok = True
            except ValueError:
                ok = False
        checks.append(
            {
                "field": "issue_date",
                "actual": raw_date,
                "ok": ok,
                "reason": "valid ISO date" if ok else "expected YYYY-MM-DD",
            }
        )
    total = actual.get("total_cents")
    total_ok = _is_non_negative_int(total)
    checks.append(
        {
            "field": "total_cents",
            "actual": total,
            "ok": total_ok,
            "reason": (
                "valid integer minor units"
                if total_ok
                else "must be a non-negative integer"
            ),
        }
    )
    if "line_items" in actual:
        items = actual.get("line_items")
        tax = actual.get("tax_cents", 0)
        tax_ok = _is_non_negative_int(tax)
        items_ok = (
            isinstance(items, list)
            and bool(items)
            and all(
                isinstance(item, dict) and _is_non_negative_int(item.get("amount_cents"))
                for item in items
            )
        )
        sum_ok = False
        computed = None
        if total_ok and tax_ok and items_ok:
            computed = sum(item["amount_cents"] for item in items) + tax
            sum_ok = computed == total
        checks.append(
            {
                "field": "line_items_sum",
                "expected": total if total_ok else None,
                "actual": computed,
                "ok": sum_ok,
                "reason": (
                    "sum(line_items) + tax_cents == total_cents"
                    if sum_ok
                    else "invalid line_items/tax_cents or arithmetic mismatch"
                ),
            }
        )
    elif "tax_cents" in actual:
        tax = actual.get("tax_cents")
        tax_ok = _is_non_negative_int(tax) and (total_ok and tax <= total)
        checks.append(
            {
                "field": "tax_cents",
                "actual": tax,
                "ok": tax_ok,
                "reason": (
                    "valid tax within total"
                    if tax_ok
                    else "tax_cents must be a non-negative integer <= total_cents"
                ),
            }
        )
    return checks


def run_verifier(mode, actual, expected=None, *, canonical=False):
    if mode == "answer_key":
        if expected is None:
            raise ValueError("answer_key mode requires an expected fixture")
        return verify_canonical(expected, actual) if canonical else verify(expected, actual)
    if mode == "invariant":
        return verify_invariant(actual)
    raise ValueError(f"Unsupported verifier mode: {mode}")
