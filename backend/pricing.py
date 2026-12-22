"""Offline comparison of candidate pricing rules without altering R0 settlement."""

from backend.policies import ranked

PRICING_VERSIONS = ("counter.v1", "first_price.v1", "second_price.v1", "rate_card.v1")


def compare_pricing(bids, budget, remaining, *, rate_card=None):
    """Compare pricing rules across eligible offers.

    Second-price pricing applies only when at least two eligible offers compete;
    single-eligible jobs are explicitly tagged as single-source routing.
    """
    candidates = [dict(bid) for bid in bids]
    eligible = ranked(candidates, budget, remaining)
    if not eligible:
        return {
            rule: {
                "rule_version": rule,
                "seller": None,
                "price": None,
                "eligible_count": 0,
                "single_source": False,
            }
            for rule in PRICING_VERSIONS
        }

    winner = eligible[0]
    single_source = len(eligible) == 1
    second_price = winner["quote"] if single_source else min(eligible[1]["quote"], budget)
    card_price = winner["quote"] if rate_card is None else min(rate_card.get(winner["id"], winner["quote"]), budget)
    return {
        "counter.v1": {
            "rule_version": "counter.v1",
            "seller": winner["id"],
            "price": winner["quote"] - 1,
            "eligible_count": len(eligible),
            "single_source": single_source,
        },
        "first_price.v1": {
            "rule_version": "first_price.v1",
            "seller": winner["id"],
            "price": winner["quote"],
            "eligible_count": len(eligible),
            "single_source": single_source,
        },
        "second_price.v1": {
            "rule_version": "second_price.v1",
            "seller": winner["id"],
            "price": second_price,
            "eligible_count": len(eligible),
            "single_source": single_source,
        },
        "rate_card.v1": {
            "rule_version": "rate_card.v1",
            "seller": winner["id"],
            "price": card_price,
            "eligible_count": len(eligible),
            "single_source": single_source,
        },
    }
