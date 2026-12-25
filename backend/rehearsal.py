"""Offline check of the comparison pipeline. Synthetic data cannot satisfy the beta gate."""

import json
import random
import re

from backend.validate_providers import Label, Study, evaluate

LAYOUTS = (
    "{vendor}\nInvoice {invoice}\nTotal due USD {amount}",
    "Vendor: {vendor}\nInvoice: {invoice}\nAmount due: USD {amount}",
    "Invoice {invoice}\nFrom: {vendor}\nTotal due USD {amount}",
    "Supplier: {vendor} | Ref: {invoice} | Due: USD {amount}",
    "Ref: {invoice}\nSupplier: {vendor}\nDue: USD {amount}",
)


def fields(vendor, invoice, amount):
    return dict(vendor=vendor, invoice_id=invoice, total_cents=int(amount.replace(".", "")))


def lines(text):
    match = re.fullmatch(r"([^\n]+)\nInvoice (\S+)\nTotal due USD (\d+\.\d{2})", text)
    return fields(*match.groups()) if match else None


def tagged(text):
    vendor = re.search(r"(?:Vendor|Supplier|From): ([^|\n]+)", text)
    invoice = re.search(r"(?:Invoice:?|Ref:) (\S+)", text)
    total = re.search(r"USD (\d+\.\d{2})", text)
    if vendor and invoice and total:
        return fields(vendor[1].strip(), invoice[1], total[1])
    return None


def run(seed=725, group_by_layout=False):
    rng = random.Random(seed)
    layouts = list(range(5)) * 20
    rng.shuffle(layouts)
    cases, labels = {}, {}
    for index, layout in enumerate(layouts):
        key = str(index)
        cents = rng.randrange(1, 1_000_000)
        label = Label(vendor=f"Example {rng.randrange(500)}", invoice_id=f"SYN-{index:04d}",
                      total_cents=cents)
        labels[key] = label
        text = LAYOUTS[layout].format(vendor=label.vendor, invoice=label.invoice_id,
                                      amount=f"{cents // 100}.{cents % 100:02d}")
        attempts = {}
        for name, parser, quote, eta, cost in (
            ("lines", lines, 6, 3, 600), ("tagged", tagged, 8, 5, 800)
        ):
            result = parser(text)
            attempts[name] = dict(
                quote=quote, eta=eta, elapsed_ms=eta * 1000,
                outcome="delivered" if result else "abstained", result=result,
                released=result is not None, cost_micros=cost, review_seconds=0,
            )
        cases[key] = dict(layout=str(layout), budget=10, deadline_seconds=30, attempts=attempts)
    study = Study(approved_held_out=False, group_by_layout=group_by_layout, primary="cost", routing="best_value", cases=cases)
    return dict(source="synthetic_rehearsal", simulated_cost_and_latency=True,
                provider_order=["lines", "tagged"], **evaluate(study, labels))


if __name__ == "__main__":
    reports = {str(seed): {"pooled": run(seed), "grouped": run(seed, True)}
               for seed in (725, 9173)}
    print(json.dumps(reports, indent=2))
