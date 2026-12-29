"""Offline comparison tests for candidate pricing rules."""

from backend.pricing import PRICING_VERSIONS, compare_pricing


def test_pricing_rules_on_competing_and_padded_quotes():
    bids = [
        {"id": "S01", "name": "Budget", "quote": 6, "eta": 45, "expired": False},
        {"id": "S02", "name": "Standard", "quote": 8, "eta": 20, "expired": False},
        {"id": "S03", "name": "Priority", "quote": 11, "eta": 8, "expired": False},
    ]
    result = compare_pricing(bids, budget=10, remaining=60, rate_card={"S01": 7})
    assert set(result) == set(PRICING_VERSIONS)
    assert result["counter.v1"]["price"] == 5
    assert result["first_price.v1"]["price"] == 6
    assert result["second_price.v1"]["price"] == 8
    assert result["second_price.v1"]["single_source"] is False
    assert result["rate_card.v1"]["seller"] == "S01"
    assert result["rate_card.v1"]["price"] == 7
    assert result["rate_card.v1"]["single_source"] is True


def test_counter_skips_declined_offers_and_handles_all_declining():
    bids = [
        {"id": "S01", "name": "Budget", "quote": 5, "eta": 20, "expired": False},
        {"id": "S02", "name": "Standard", "quote": 8, "eta": 20, "expired": False},
    ]
    fallback = compare_pricing(bids, budget=10, remaining=30, floors={"S01": 5, "S02": 7})
    assert fallback["counter.v1"]["seller"] == "S02"
    assert fallback["counter.v1"]["price"] == 7

    all_declined = compare_pricing(bids, budget=10, remaining=30, floors={"S01": 5, "S02": 8})
    assert all_declined["counter.v1"]["seller"] is None
    assert all_declined["counter.v1"]["price"] is None
    assert all_declined["counter.v1"]["eligible_count"] == 2


def test_rate_card_filters_and_ranks_by_card_price():
    bids = [
        {"id": "S01", "name": "Budget", "quote": 5, "eta": 20, "expired": False},
        {"id": "S02", "name": "Standard", "quote": 8, "eta": 20, "expired": False},
    ]
    res = compare_pricing(bids, budget=10, remaining=30, rate_card={"S01": 14, "S02": 7})
    assert res["rate_card.v1"]["seller"] == "S02"
    assert res["rate_card.v1"]["price"] == 7
    assert res["rate_card.v1"]["eligible_count"] == 1
    assert res["rate_card.v1"]["single_source"] is True

    over_cap = compare_pricing(bids, budget=10, remaining=30, rate_card={"S01": 14, "S02": 11})
    assert over_cap["rate_card.v1"]["seller"] is None
    assert over_cap["rate_card.v1"]["price"] is None
    assert over_cap["rate_card.v1"]["eligible_count"] == 0
    assert over_cap["rate_card.v1"]["single_source"] is False


def test_pricing_rules_handle_ties_single_source_and_expired_offers():
    tied = [
        {"id": "S02", "name": "Standard", "quote": 8, "eta": 20, "expired": False},
        {"id": "S01", "name": "Budget", "quote": 8, "eta": 20, "expired": False},
    ]
    res = compare_pricing(tied, budget=9, remaining=30)
    assert res["second_price.v1"]["seller"] == "S01"
    assert res["second_price.v1"]["price"] == 8

    single = [
        {"id": "S01", "name": "Budget", "quote": 6, "eta": 20, "expired": True},
        {"id": "S02", "name": "Standard", "quote": 8, "eta": 20, "expired": False},
    ]
    solo = compare_pricing(single, budget=10, remaining=30)
    assert solo["second_price.v1"]["seller"] == "S02"
    assert solo["second_price.v1"]["price"] == 8
    assert solo["second_price.v1"]["single_source"] is True

    none = compare_pricing(single, budget=7, remaining=30)
    assert all(row["seller"] is None and row["price"] is None for row in none.values())


def test_padding_a_quote_raises_the_counter_but_not_the_posted_rate():
    from backend.pricing_study import study

    report = study()
    base, padded, solo, solo_padded, _, tied = report["results"]
    assert base["prices"]["counter.v1"] == 5
    assert padded["prices"]["counter.v1"] == 6
    assert padded["prices"]["first_price.v1"] == 7
    assert padded["prices"]["rate_card.v1"] == base["prices"]["rate_card.v1"] == 6
    assert padded["prices"]["second_price.v1"] == base["prices"]["second_price.v1"] == 8
    assert solo["prices"]["second_price.v1"] is solo_padded["prices"]["second_price.v1"] is None
    assert tied["prices"]["second_price.v1"] == 7
