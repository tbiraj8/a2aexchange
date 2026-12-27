import pytest

from backend.routing import rank_offers


@pytest.mark.parametrize("strategy,winner", [
    ("cheapest", "a"), ("fastest", "c"), ("highest_quality", "b"),
    ("best_value", "b"), ("custom", "c"),
])
def test_strategy_ranks_only_feasible_offers(strategy, winner):
    bids = [dict(id=sid, quote=price, eta=eta, expired=sid == "x") for sid, price, eta in
            [("a", 5, 20), ("b", 7, 15), ("c", 9, 8), ("x", 2, 1), ("y", 11, 1), ("z", 2, 31)]]
    history = {"a": (65, 100), "b": (99, 100), "c": (96, 100)}
    result = rank_offers(bids, 10, 30, strategy, history, {"speed": 95, "cost": 5, "quality": 0})
    assert len(result) == 3 and result[0]["id"] == winner


def test_cold_start_breaks_ties_by_quote_then_id():
    bids = [dict(id=s, quote=7, eta=5, expired=False) for s in ("z", "a")]
    first = rank_offers(bids, 10, 30, "best_value", {})[0]
    assert first["id"] == "a" and first["samples"] == 0


def test_weighted_speed_uses_observed_latency_without_overriding_deadline():
    bids = [dict(id=sid, quote=7, eta=eta, expired=False) for sid, eta in
            [("a", 3), ("b", 4), ("c", 31)]]
    history = {"a": (3, 3, 12000), "b": (3, 3, 1000), "c": (3, 3, 1)}
    assert [b["id"] for b in rank_offers(bids, 10, 30, "best_value", history)] == ["b", "a"]
    assert rank_offers(bids, 10, 30, "fastest", history)[0]["id"] == "a"
