"""Evaluate previously collected provider attempts locally. Never send labels."""

import argparse
import json
import re
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from backend.policies import verify
from backend.routing import LAYOUT_PATTERN, Strategy, Weights, rank_offers


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Label(Strict):
    vendor: str = Field(min_length=1)
    invoice_id: str = Field(min_length=1)
    total_cents: int = Field(ge=0)


class Attempt(Strict):
    quote: int = Field(ge=2)
    eta: int = Field(gt=0)
    elapsed_ms: int | None = Field(ge=0)
    outcome: Literal["delivered", "missing", "abstained", "error"]
    result: dict | None
    released: bool
    cost_micros: int = Field(ge=0)
    review_seconds: int = Field(ge=0)


class Case(Strict):
    layout: str = Field(min_length=1)
    budget: int = Field(gt=0)
    deadline_seconds: int = Field(gt=0)
    attempts: dict[str, Attempt] = Field(min_length=2, max_length=3)


class Study(Strict):
    routing: Strategy = "best_value"
    weights: Weights | None = None
    group_by_layout: bool = False
    approved_held_out: bool
    primary: Literal["cost", "review"]
    cases: dict[str, Case] = Field(min_length=1)


    @model_validator(mode="after")
    def check_policy(self):
        if self.group_by_layout and any(
            not re.fullmatch(LAYOUT_PATTERN, case.layout) for case in self.cases.values()
        ):
            raise ValueError("Grouped studies require gateway-compatible layout codes")
        if (self.routing == "custom") != (self.weights is not None):
            raise ValueError("Only custom routing requires weights")
        return self


def evaluate(study, labels):
    if set(labels) != set(study.cases):
        raise ValueError("One independent label is required per case")
    names = sorted(next(iter(study.cases.values())).attempts)
    groups = {name: [] for name in names}
    routed = []
    spreads = []
    histories = {}
    weights = study.weights.model_dump() if study.weights else None
    for key, case in study.cases.items():
        if sorted(case.attempts) != names:
            raise ValueError("Include all providers, including explicit missing attempts")
        offers = [
            dict(id=name, quote=a.quote, eta=a.eta, expired=False)
            for name, a in case.attempts.items()
        ]
        # Only opt in for layout codes available at submission time.
        history = histories.setdefault(case.layout if study.group_by_layout else None, {})
        eligible = rank_offers(offers, case.budget, case.deadline_seconds, study.routing, history, weights)
        if len(eligible) >= 2:
            quotes = [bid["quote"] for bid in eligible]
            spreads.append(max(quotes) - min(quotes))
        chosen = eligible[0]["id"] if eligible else None
        for name, attempt in case.attempts.items():
            if attempt.eta > case.deadline_seconds or attempt.quote > case.budget:
                if (
                    attempt.released
                    or attempt.cost_micros
                    or attempt.review_seconds
                    or attempt.elapsed_ms is not None
                    or attempt.result is not None
                    or attempt.outcome != "missing"
                ):
                    raise ValueError("Excluded offers must have no attempt or spend")
                continue
            if attempt.outcome == "delivered" and (
                attempt.elapsed_ms is None or attempt.result is None
            ):
                raise ValueError("A delivery requires timing and result")
            timely = (
                attempt.outcome == "delivered" and attempt.elapsed_ms < case.deadline_seconds * 1000
            )
            success = timely and all(
                c["ok"] for c in verify(labels[key].model_dump(), attempt.result)
            )
            row = dict(
                success=success,
                timely=timely,
                cost=attempt.cost_micros,
                review=attempt.review_seconds,
                wrong=attempt.released and not success,
                refund=success and not attempt.released,
                missing=attempt.outcome == "missing",
                abstained=attempt.outcome == "abstained",
                error=attempt.outcome == "error",
                late=attempt.outcome == "delivered" and not timely,
                elapsed_ms=attempt.elapsed_ms,
            )
            groups[name].append(row)
            if name == chosen:
                routed.append(row)
                # Replay only the selected provider's settlement, never the hidden label.
                paid, samples = history.get(name, (0, 0))
                history[name] = (paid + int(attempt.released), samples + 1)

    def metrics(rows):
        totals = {
            k: sum(r[k] for r in rows)
            for k in (
                "success",
                "timely",
                "wrong",
                "refund",
                "missing",
                "abstained",
                "error",
                "late",
                "cost",
                "review",
            )
        }
        times = sorted(r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None)
        count = len(study.cases)
        return dict(
            **totals,
            submitted=count,
            timed=len(times),
            p50_ms=times[(len(times) - 1) // 2] if times else None,
            p95_ms=times[(95 * len(times) - 1) // 100] if times else None,
            unmatched=count - len(rows),
            cost_per_success=totals["cost"] / totals["success"] if totals["success"] else None,
            review_per_job=totals["review"] / count,
        )

    direct = [metrics(groups[name]) for name in names]
    route = metrics(routed)
    metric = "cost_per_success" if study.primary == "cost" else "review_per_job"
    def primary_value(row):
        if study.primary == "cost":
            return Fraction(row["cost"], row["success"])
        return Fraction(row["review"], row["submitted"])

    base = min(
        (r for r in direct if r["success"]),
        key=lambda r: (primary_value(r), -r["success"], -r["timely"]),
        default=None,
    )
    # A cheap fixed baseline can obscure a different provider that beats
    # routing on both price and quality. Keep this separate from the gate.
    better_direct = [
        index for index, row in enumerate(direct)
        if row["success"] and route["success"]
        and row["success"] >= route["success"]
        and row["timely"] >= route["timely"]
        and row["wrong"] <= route["wrong"]
        and primary_value(row) < primary_value(route)
    ]
    layouts = len({case.layout for case in study.cases.values()})
    enough = study.approved_held_out and len(study.cases) >= 100 and layouts >= 5
    improvement = None
    if base and base[metric] and route["success"]:
        improvement = round(100 * (1 - route[metric] / base[metric]), 4)
    if study.primary == "cost":
        meets_target = bool(
            base
            and base["cost"] > 0
            and route["success"] > 0
            and route["cost"] * base["success"] * 10 <= base["cost"] * route["success"] * 9
        )
    else:
        meets_target = bool(
            base
            and base["review"] > 0
            and route["review"] * 10 <= base["review"] * 9
        )
    passed = bool(
        enough
        and meets_target
        and base
        and route["success"] >= base["success"]
        and route["timely"] >= base["timely"]
        and route["wrong"] == 0
    )
    return dict(
        routing=study.routing,
        group_by_layout=study.group_by_layout,
        weights=weights,
        verdict="insufficient_evidence" if not enough else ("passed" if passed else "failed"),
        primary=study.primary,
        layouts=layouts,
        sufficient_data=enough,
        competition=dict(
            unmatched=route["unmatched"],
            single_source=len(routed) - len(spreads),
            multiple_offers=len(spreads),
            mean_quote_spread_credits=sum(spreads) / len(spreads) if spreads else None,
        ),
        better_direct_indices=better_direct,
        direct=direct,
        baseline_index=direct.index(base) if base else None,
        routed=route,
        improvement_percent=improvement,
        passed=passed,
    )


def read_unique(path):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate study or label field")
        return result

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("labels", type=Path)
    args = parser.parse_args()
    try:
        study = Study.model_validate(read_unique(args.study))
        labels = {
            k: Label.model_validate(v) for k, v in read_unique(args.labels).items()
        }
        report = evaluate(study, labels)
    except (ValidationError, ValueError, AttributeError, OSError):
        parser.error("Invalid study, offers or label set. Check the offline evaluation format.")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
