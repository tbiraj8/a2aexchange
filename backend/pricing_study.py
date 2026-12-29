"""Replay a one-credit increase against fixed competing offers without trading."""

import json

from backend.pricing import compare_pricing


def study():
    results = []
    for scenario, competitor in (("competition", 8), ("single_source", 11), ("tie_after_padding", 7)):
        for increase in (0, 1):
            offers = [
                dict(id="S01", quote=6 + increase, eta=5, expired=False),
                dict(id="S02", quote=competitor, eta=5, expired=False),
            ]
            rules = compare_pricing(offers, 10, 30, rate_card={"S01": 6, "S02": 8})
            # A single bidder has no second price. The simulator's fallback is a direct quote.
            prices = {rule: result["price"] for rule, result in rules.items()}
            if rules["second_price.v1"]["single_source"]:
                prices["second_price.v1"] = None
            results.append(dict(scenario=scenario, quotes=[o["quote"] for o in offers],
                                eligible=rules["first_price.v1"]["eligible_count"], prices=prices))
    return dict(source="synthetic", budget=10, seconds=30, posted_prices=[6, 8], results=results)


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
