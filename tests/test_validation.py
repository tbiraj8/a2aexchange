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
            b_cost = base_value if primary == "cost" else 100
            r_cost = route_value if primary == "cost" else 100
            b_rev = base_value if primary == "review" else 10
            r_rev = route_value if primary == "review" else 10
            cases[str(i)] = dict(
                layout=str(i % 5),
                budget=10,
                deadline_seconds=10,
                attempts={
                    "a": attempt(9, b_cost, b_rev),
                    "b": attempt(5, r_cost, r_rev),
                },
            )
        return Study(approved_held_out=True, primary=primary, cases=cases), dict.fromkeys(
            cases, label
        )

    # Exact 10% improvement (90 / 100) passes; 1 unit over (91 / 100) fails.
    for primary in ("cost", "review"):
        study_pass, labels_pass = make_study(primary, 100, 90)
        assert evaluate(study_pass, labels_pass)["passed"] is True
        study_fail, labels_fail = make_study(primary, 100, 91)
        assert evaluate(study_fail, labels_fail)["passed"] is False
