"""Generate a reproducible synthetic cohort in two separate private files."""

import argparse
import json
from pathlib import Path
import random

LAYOUTS = (
    "{vendor}\nInvoice {invoice}\nTotal due USD {amount}",
    "Vendor: {vendor}\nInvoice: {invoice}\nAmount due: USD {amount}",
    "Invoice {invoice}\nFrom: {vendor}\nTotal due USD {amount}",
    "Supplier: {vendor} | Ref: {invoice} | Due: USD {amount}",
    "Ref: {invoice}\nSupplier: {vendor}\nDue: USD {amount}",
)


def cohort(seed=20261227):
    rng = random.Random(seed)
    order = list(range(len(LAYOUTS))) * 20
    rng.shuffle(order)
    documents, labels = {}, {}
    for i, layout in enumerate(order):
        key = f"case-{i:03d}"
        vendor = rng.choice(["Willow", "Cedar", "Orion", "Blue", "Aspen"]) + " " + rng.choice(
            ["Paper", "Tools", "Supply", "Metals", "Freight"]
        )
        invoice = f"PX-{i:04d}"
        cents = rng.randrange(1, 1_000_000)
        text = LAYOUTS[layout].format(vendor=vendor, invoice=invoice,
                                     amount=f"{cents // 100}.{cents % 100:02d}")
        documents[key] = dict(layout=f"form_{layout}", text=text)
        labels[key] = dict(vendor=vendor, invoice_id=invoice, total_cents=cents)
    return documents, labels


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, data in zip(("documents", "labels"), cohort(), strict=True):
        with (folder / f"{name}.json").open("x") as output:
            json.dump(data, output)
