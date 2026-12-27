"""Local synthetic comparison with three separately credentialed model sellers."""

from contextlib import closing
from functools import partial
import argparse
import json
import sqlite3
import subprocess
import sys
import time

from trade_check import purchase, run


MODELS = {"qwen": "qwen2.5:0.5b", "llama": "llama3.2:1b", "gemma": "gemma2:2b"}


def compete(api, owner, stage, models, stack, *, base_quotes):
    def call(path, token, data=None, method=None):
        response = api.request(method or ("POST" if data else "GET"), path, json=data,
                               headers={"Authorization": "Bearer " + token})
        return response.raise_for_status().json()

    url = str(api.base_url).rstrip("/")
    buyer = call("/registry", owner, dict(name="buyer", role="buyer"))["token"]
    journals = {}
    for name, model in zip(base_quotes, models, strict=True):
        base = base_quotes[name]
        seller = call("/registry", owner, dict(name=name, role="seller"))
        journal = journals[seller["account"]] = stage / f"{name}.sqlite"
        env = dict(EXCHANGE_URL=url, TOKEN=seller["token"], AGENT_ID=seller["account"],
                   QUOTE=str(base), FLOOR=str(base - 1), ETA="10", EXTRACTOR="ollama",
                   OLLAMA_MODEL=model, SELLER_JOURNAL=str(journal), DYNAMIC_PRICING="yes")
        process = stack.enter_context(subprocess.Popen(
            [sys.executable, "client.py"], cwd=stage, env=env, stdout=subprocess.DEVNULL,
        ))
        stack.callback(process.terminate)
    end = time.monotonic() + 15
    while len(call("/directory", buyer)) != 3:
        if time.monotonic() >= end:
            raise RuntimeError("All three sellers must be online")
        time.sleep(0.25)

    report = []
    paid = attempts = settlements = 0
    for invoice in ("demo-02", "demo-03"):
        # Run competition before individual baselines for this invoice.
        for mode in ("market", *MODELS):
            group = list(MODELS) if mode == "market" else [mode]
            call("/grant", owner, dict(per_job=10, daily=100, sellers=group), "PUT")
            result, elapsed = purchase(url, buyer, invoice, min(3, len(group)))
            jobs = result.get("attempts", [result["job"]])
            trace = []
            seen = set()
            for job in jobs:
                attempts += 1
                meta = call(f"/tasks/{job}", buyer)["metadata"]
                receipt = call(f"/jobs/{job}/receipt", buyer)
                seller = receipt["seller"]
                if seen.intersection(b["id"] for b in meta["offers"]):
                    raise RuntimeError("Prior seller invited again")
                if not trace and len(meta["offers"]) != len(group):
                    raise RuntimeError("Incomplete quote competition")
                entry = dict(job=job, outcome=meta["outcome"], seller=seller, price=receipt["price"],
                             offers=meta["offers"], ranking=meta["ranking"], receipt=receipt["sha256"])
                trace.append(entry)
                if seller is None:
                    continue
                seen.add(seller)
                settlements += 1
                if len(receipt["transfers"]) != 2 or not 0 < receipt["price"] <= 10:
                    raise RuntimeError("Invalid settlement")
                with closing(sqlite3.connect(journals[seller].as_uri() + "?mode=ro", uri=True)) as db:
                    db.row_factory = sqlite3.Row
                    row = db.execute(
                        "SELECT status, elapsed_ms, input_tokens, output_tokens FROM extraction_metrics "
                        "WHERE assignment_id=?", (receipt["assignment_id"],)
                    ).fetchone()
                    if not row:
                        raise RuntimeError("Missing inference measurements")
                    entry["inference"] = dict(row)
            cost = result["price"] if result["outcome"] == "PAID" else 0
            paid += cost
            report.append(dict(invoice=invoice, mode=mode, elapsed_ms=elapsed, credits_paid=cost,
                               outcome=result["outcome"], attempts=trace))
            print(invoice, mode, result["outcome"], elapsed, "ms", file=sys.stderr)
    statement = call("/operations/statement", owner)
    ledger = call("/operations/reconciliation", owner)
    if (not ledger["ok"] or ledger["jobs_checked"] != attempts or not statement["reconciled"]
            or statement["available_credits"] != 100 - paid or statement["held_credits"]
            or len(statement["movements"]) != settlements * 2):
        raise RuntimeError("Ledger mismatch")
    print(json.dumps(dict(models=MODELS, base_quotes=base_quotes, orders=report, paid=paid, held=0, reconciled=True), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discount-llama", action="store_true",
                        help="Lower Llama's initial quote to exercise an alternative first award")
    args = parser.parse_args()
    quotes = dict(qwen=6, llama=5 if args.discount_llama else 7, gemma=8)
    run(partial(compete, base_quotes=quotes), list(MODELS.values()))
