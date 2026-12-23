"""Offline comparison of candidate pricing rules without altering R0 settlement."""

from backend.policies import FLOORS, negotiate, ranked

PRICING_VERSIONS = ("counter.v1", "first_price.v1", "second_price.v1", "rate_card.v1")


def _empty(rule):
    return {
        "rule_version": rule,
        "seller": None,
        "price": None,
        "eligible_count": 0,
        "single_source": False,
    }


def compare_pricing(bids, budget, remaining, *, floors=FLOORS, rate_card=None):
    """Compare pricing rules across eligible offers.

    - ``counter.v1`` reuses ``negotiate()`` with explicit floors so declined
      counters skip to the next eligible seller.
    - ``second_price.v1`` applies only when at least two eligible offers compete;
      single-eligible jobs are explicitly tagged as single-source routing.
    - ``rate_card.v1`` evaluates each seller at its listed card rate before
      filtering and ranking, excluding unaffordable or unlisted rates.
    """
    counter_bids = [dict(bid) for bid in bids]
    counter_winner = negotiate(counter_bids, budget, remaining, floors=floors)

    eligible = ranked([dict(bid) for bid in bids], budget, remaining)
    if eligible:
        winner = eligible[0]
        single_source = len(eligible) == 1
        second_price = winner["quote"] if single_source else min(eligible[1]["quote"], budget)
        counter_result = (
            {
                "rule_version": "counter.v1",
                "seller": counter_winner["id"],
                "price": counter_winner["counter"],
                "eligible_count": len(eligible),
                "single_source": single_source,
            }
            if counter_winner
            else {
                **_empty("counter.v1"),
                "eligible_count": len(eligible),
                "single_source": single_source,
            }
        )
        first_result = {
            "rule_version": "first_price.v1",
            "seller": winner["id"],
            "price": winner["quote"],
            "eligible_count": len(eligible),
            "single_source": single_source,
        }
        second_result = {
            "rule_version": "second_price.v1",
            "seller": winner["id"],
            "price": second_price,
            "eligible_count": len(eligible),
            "single_source": single_source,
        }
    else:
        counter_result = _empty("counter.v1")
        first_result = _empty("first_price.v1")
        second_result = _empty("second_price.v1")

    card_bids = (
        [dict(bid) for bid in bids]
        if rate_card is None
        else [dict(bid, quote=rate_card[bid["id"]]) for bid in bids if bid["id"] in rate_card]
    )
    card_eligible = ranked(card_bids, budget, remaining)
    if card_eligible:
        card_winner = card_eligible[0]
        rate_result = {
            "rule_version": "rate_card.v1",
            "seller": card_winner["id"],
            "price": card_winner["quote"],
            "eligible_count": len(card_eligible),
            "single_source": len(card_eligible) == 1,
        }
    else:
        rate_result = _empty("rate_card.v1")

    return {
        "counter.v1": counter_result,
        "first_price.v1": first_result,
        "second_price.v1": second_result,
        "rate_card.v1": rate_result,
    }
