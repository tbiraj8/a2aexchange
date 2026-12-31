"""Run isolated comparisons against the ten bundled synthetic text invoices."""

import argparse
import asyncio
import json
import math
from collections import Counter

import httpx

from backend.extractors import Provider, Result, configure, extract
from backend.routing import rank_offers
from backend.policies import answers, FIXTURES, responses, SELLERS, negotiate, verify


# Synthetic offers, independent of actual provider billing and measured latency.
OFFERS = {"openai": SELLERS[1], "gemini": SELLERS[2], "ollama": ("S01", "Local", 6, 25)}


def offer(provider):
    sid, _, quote, eta = OFFERS[provider.name]
    return dict(id=sid, quote=quote, eta=eta, expired=False)


def evaluate(key, provider, price, result, deadline):
    status = result.status
    if status == "delivered":
        failures = [c["field"] for c in verify(answers()[key], result.fields) if not c["ok"]]
        status = "correct" if not failures else "mismatch"
    if result.elapsed_ms >= deadline * 1000 and status != "timeout":
        status = "late"
    cost = None
    if provider.rates and result.tokens:
        cost = sum(n * rate for n, rate in zip(result.tokens, provider.rates, strict=True))
    return dict(
        invoice=key,
        provider=provider.name,
        outcome=status,
        elapsed_ms=result.elapsed_ms,
        tokens=result.tokens,
        estimated_nanodollars=cost,
        paid_credits=price if status == "correct" else 0,
        refunded_credits=0 if status == "correct" else price,
    )


def summary(rows):
    outcomes = Counter(r["outcome"] for r in rows)
    times = sorted(r["elapsed_ms"] for r in rows if "elapsed_ms" in r)
    costs = [r["estimated_nanodollars"] for r in rows if "elapsed_ms" in r]
    total = sum(costs) if costs and None not in costs else None
    successes = outcomes["correct"]
    return dict(
        submitted=len(rows),
        attempted=len(times),
        correct_on_time=successes,
        delivered_on_time=successes + outcomes["mismatch"],
        timeouts=outcomes["timeout"] + outcomes["late"],
        outcomes=dict(outcomes),
        failed=successes == 0,
        p50_ms=times[math.ceil(len(times) * 0.5) - 1] if times else None,
        p95_ms=times[math.ceil(len(times) * 0.95) - 1] if times else None,
        estimated_nanodollars=total,
        estimated_nanodollars_per_success=round(total / successes)
        if total is not None and successes
        else None,
        paid_credits=sum(r.get("paid_credits", 0) for r in rows),
        refunded_credits=sum(r.get("refunded_credits", 0) for r in rows),
        attempts=rows,
    )


async def compare(client, providers, limit, budget, deadline, live=False):
    invoices = json.loads((FIXTURES / "invoices.json").read_text())
    keys = list(invoices)[:limit]
    offers = [offer(p) for p in providers]
    # Commit to routing before reading answers, measurements or provider outputs.
    history = {}
    rows = {p.name: [] for p in providers}
    routed = []
    for key in keys:
        ranking = rank_offers([b.copy() for b in offers], budget, deadline, "best_value", history)
        winner = ranking[0] if ranking else None
        unmatched = dict(invoice=key, outcome="unmatched")
        selected = unmatched
        for provider, bid in zip(providers, offers, strict=True):
            accepted = negotiate([bid.copy()], budget, deadline)
            if not accepted:
                rows[provider.name].append(unmatched)
                continue
            if live:
                result = await extract(client, provider, invoices[key], deadline)
            else:
                result = Result("delivered", bid["eta"] * 1000, responses()[key])
            row = evaluate(key, provider, accepted["counter"], result, deadline)
            rows[provider.name].append(row)
            if winner and winner["id"] == bid["id"]:
                selected = row
                paid, samples = history.get(bid["id"], (0, 0))
                history[bid["id"]] = (paid + int(row["outcome"] == "correct"), samples + 1)
        routed.append(selected)
    return dict(
        mode="live" if live else "recorded",
        routing="best_value",
        dataset="synthetic-text-v1",
        budget_credits=budget,
        deadline_seconds=deadline,
        providers={
            p.name: dict(model=p.model, offer=b, rates_nanodollars=p.rates)
            for p, b in zip(providers, offers, strict=True)
        },
        calls=sum("elapsed_ms" in r for group in rows.values() for r in group) if live else 0,
        direct={name: summary(group) for name, group in rows.items()},
        routed=summary(routed),
    )


async def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Use OpenAI and Gemini on synthetic text"
    )
    parser.add_argument("--ollama", action="store_true", help="Include local Ollama in live mode")
    parser.add_argument("--limit", type=int, choices=range(1, 11), default=1)
    parser.add_argument("--budget", type=int, default=11, help="Simulated credits per invoice")
    parser.add_argument("--deadline", type=int, default=30, help="Seconds per provider")
    args = parser.parse_args()
    if not 1 <= args.budget <= 2147483647 or not 1 <= args.deadline <= 300:
        parser.error("Use a positive 32-bit credit cap and a deadline of 1–300 seconds")
    try:
        providers = [
            configure(name) if args.live else Provider(name, "recorded", "") for name in OFFERS
            if not args.live or name != "ollama" or args.ollama
        ]
    except ValueError as error:
        parser.error(str(error))
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        report = await compare(client, providers, args.limit, args.budget, args.deadline, args.live)
    print(json.dumps(report, indent=2))
    return int(report["routed"]["failed"])


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
