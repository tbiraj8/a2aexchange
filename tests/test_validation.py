import json

from backend.policies import ANSWERS
from backend.validate_providers import Label, Study, evaluate


def test_validation_requires_held_out_coverage_and_never_releases_wrong_results():
    label = Label.model_validate(ANSWERS["demo-01"])

    def sample(quote):
        return dict(
            quote=quote,
            eta=3,
            elapsed_ms=1500,
            outcome="delivered",
            result=label.model_dump(),
            released=True,
            cost_micros=quote * 100,
            review_seconds=5,
        )

    cases = {
        str(i): dict(
            layout=str(i % 5),
            budget=10,
            deadline_seconds=10,
            attempts={"a": sample(5 if i % 2 else 9), "b": sample(9 if i % 2 else 5)},
        )
        for i in range(100)
    }
    labels = dict.fromkeys(cases, label)
    study = Study(approved_held_out=False, primary="cost", cases=cases)
    assert not evaluate(study, labels)["passed"]
    study.approved_held_out = True
    report = evaluate(study, labels)
    assert report["passed"] and report["routed"]["cost_per_success"] == 500
    assert label.vendor not in json.dumps(report)
    study.cases["0"].attempts["b"].result["total_cents"] += 1
    report = evaluate(study, labels)
    assert report["routed"]["wrong"] == 1 and not report["passed"]
    study.cases["0"].attempts["b"].outcome = "abstained"
    assert evaluate(study, labels)["routed"]["abstained"] == 1


def test_ten_percent_gate_uses_exact_integer_cross_products():
    label = Label.model_validate(ANSWERS["demo-01"])

    def make_study(primary, base_value, route_value, count=100):
        def attempt(quote, cost, review):
            return dict(
                quote=quote,
                eta=3,
                elapsed_ms=1500,
                outcome="delivered",
                result=label.model_dump(),
                released=True,
                cost_micros=cost,
                review_seconds=review,
            )

        cases = {}
        for i in range(count):
            a_wins = i % 2 == 0
            winner_val = route_value
            loser_val = 200 - route_value
            a_metric = winner_val if a_wins else loser_val
            b_metric = loser_val if a_wins else winner_val
            cases[str(i)] = dict(
                layout=str(i % 5),
                budget=10,
                deadline_seconds=10,
                attempts={
                    "a": attempt(
                        5 if a_wins else 9,
                        a_metric if primary == "cost" else 100,
                        a_metric if primary == "review" else 10,
                    ),
                    "b": attempt(
                        9 if a_wins else 5,
                        b_metric if primary == "cost" else 100,
                        b_metric if primary == "review" else 10,
                    ),
                },
            )
        return Study(approved_held_out=True, primary=primary, cases=cases), dict.fromkeys(
            cases, label
        )

    # Exact 10% improvement (90 vs 100) passes; 1 unit over (91 vs 100) fails.
    for primary, metric in (("cost", "cost_per_success"), ("review", "review_per_job")):
        study_pass, labels_pass = make_study(primary, 100, 90)
        report_pass = evaluate(study_pass, labels_pass)
        assert report_pass["baseline_index"] is not None
        assert report_pass["direct"][report_pass["baseline_index"]][metric] == 100
        assert report_pass["routed"][metric] == 90
        assert report_pass["passed"] is True

        study_fail, labels_fail = make_study(primary, 100, 91)
        report_fail = evaluate(study_fail, labels_fail)
        assert report_fail["baseline_index"] is not None
        assert report_fail["direct"][report_fail["baseline_index"]][metric] == 100
        assert report_fail["routed"][metric] == 91
        assert report_fail["passed"] is False


def test_report_separates_competition_from_coverage_and_flags_better_provider():
    label = Label.model_validate(ANSWERS["demo-01"])

    def attempt(quote, cost=0, elapsed=None):
        delivered = elapsed is not None
        return dict(
            quote=quote, eta=2, cost_micros=cost, review_seconds=0, elapsed_ms=elapsed,
            outcome="delivered" if delivered else "missing",
            result=label.model_dump() if delivered else None, released=delivered,
        )

    def case(a, b):
        return dict(layout="sample", budget=10, deadline_seconds=10, attempts={"a": a, "b": b})

    cases = {
        "two": case(attempt(5, 90, 3000), attempt(9, 10, 1000)),
        "one": case(attempt(11), attempt(9, 10, 2000)),
        "none": case(attempt(11), attempt(12)),
        "tie": case(attempt(5, 50, 500), attempt(5, 10, 700)),
    }
    study = Study(approved_held_out=False, primary="cost", cases=cases)
    report = evaluate(study, dict.fromkeys(cases, label))
    assert report["competition"] == dict(
        unmatched=1, single_source=1, multiple_offers=2, mean_quote_spread_credits=2,
    )
    assert report["better_direct_indices"] == [1]
    assert report["routed"]["timed"] == 3
    assert report["routed"]["p50_ms"] == 2000
    assert report["routed"]["p95_ms"] == 3000
    # Both sellers have one paid award before the final quote tie. B's earlier
    # 1s delivery beats A's 3s, even though A's unseen current result is faster.
    assert report["selections_by_index"] == [1, 2]
    assert report["routed"]["cost"] == 90 + 10 + 10
    assert label.vendor not in json.dumps(report)


def test_excluded_offer_cannot_hide_a_timed_or_completed_attempt():
    import pytest

    label = Label.model_validate(ANSWERS["demo-01"])
    excluded = dict(
        quote=11, eta=1, cost_micros=0, review_seconds=0, outcome="missing",
        elapsed_ms=None, result=None, released=False,
    )
    study = Study(approved_held_out=False, primary="review", cases={
        "one": dict(layout="sample", budget=10, deadline_seconds=10,
                    attempts={"a": excluded, "b": excluded}),
    })
    report = evaluate(study, {"one": label})
    assert report["competition"]["mean_quote_spread_credits"] is None
    assert report["routed"]["p95_ms"] is None
    assert not report["passed"]
    for changes in ({"elapsed_ms": 0}, {"result": {}}):
        attempt = study.cases["one"].attempts["a"]
        study.cases["one"].attempts["a"] = attempt.model_copy(update={**excluded, **changes})
        with pytest.raises(ValueError, match="Excluded offers"):
            evaluate(study, {"one": label})


def test_preselected_custom_strategy_respects_limits_and_cannot_pass_without_data():
    label = Label.model_validate(ANSWERS["demo-01"])
    common = dict(outcome="delivered", result=label.model_dump(), released=True,
                  elapsed_ms=1000, review_seconds=0)
    study = Study(approved_held_out=True, primary="cost", routing="custom",
                  weights=dict(quality=0, cost=0, speed=100),
                  cases={"one": dict(layout="a", budget=10, deadline_seconds=30,
                        attempts={"slow":dict(**common, eta=20, quote=4, cost_micros=10),
                                  "fast":dict(**common, eta=5, quote=8, cost_micros=20)})})
    report = evaluate(study, {"one":label})
    assert report["routed"]["cost"] == 20
    assert report["verdict"] == "insufficient_evidence" and not report["passed"]


def test_history_uses_only_previous_selected_outcomes_and_weights_require_custom():
    import pytest

    label = Label.model_validate(ANSWERS["demo-01"])
    case = dict(layout="a", budget=10, deadline_seconds=30, attempts={
        name: dict(quote=quote, eta=3, elapsed_ms=1000, outcome="delivered",
                   result=label.model_dump(), released=False, cost_micros=quote, review_seconds=0)
        for name, quote in [("a", 5), ("b", 6)]
    })
    params = dict(approved_held_out=False, primary="cost", cases={"one": case, "two": case})
    with pytest.raises(ValueError):
        Study(**params, weights=dict(speed=0, quality=100, cost=0))
    report = evaluate(Study(**params), {"one": label, "two": label})
    # A's refund lowers its score. B's unselected refund has no effect.
    assert report["routed"]["cost"] == 11


def test_rehearsal_compares_all_layouts_without_certifying_synthetic_data():
    from backend.rehearsal import run

    report = run()
    assert report["layouts"] == 5 and report["competition"]["multiple_offers"] == 100
    assert [p["success"] for p in report["direct"]] == [20, 80]
    assert report["routed"]["submitted"] == 100
    assert report["verdict"] == "insufficient_evidence" and not report["passed"]
    assert "SYN-" not in json.dumps(report)


def test_duplicate_provider_or_document_keys_are_rejected(tmp_path):
    import pytest
    from backend.validate_providers import read_unique

    path = tmp_path / "study.json"
    path.write_text('{"attempts":{"provider":1,"provider":2}}')
    with pytest.raises(ValueError, match="Duplicate"):
        read_unique(path)


def test_grouped_replay_learns_from_past_settlements_and_keeps_gate_closed():
    from backend.rehearsal import run

    for seed in (725, 9173):
        pooled, grouped = run(seed), run(seed, True)
        assert grouped["direct"] == pooled["direct"]
        assert grouped["routed"]["success"] > max(d["success"] for d in grouped["direct"])
        assert grouped["improvement_percent"] >= 10
        assert grouped["routed"]["wrong"] == 0
        assert grouped["verdict"] == "insufficient_evidence"
