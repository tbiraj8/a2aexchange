"""Check a private partner comparison offline. No gateway calls or credit transfers."""

import argparse
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from backend.collect_study import documents
from backend.policies import FIXTURES
from backend.study_inputs import cohort
from backend.validate_providers import Label, Strict, Study, evaluate, read_unique


Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Registration(Strict):
    # Organization code -> private correspondence reference.
    buyers: dict[str, Reference]
    sellers: dict[str, Reference]
    primary: Literal["cost", "review"]
    group_by_layout: bool
    consent_ref: Reference
    independent_labels_ref: Reference
    independent_sellers_ref: Reference
    preregistration_ref: Reference
    measurements_ref: Reference


class Overhead(Strict):
    cost_micros: int = Field(ge=0)
    review_seconds: int = Field(ge=0)


def check_partners(registration):
    organizations = [*registration.buyers, *registration.sellers]
    replies = [*registration.buyers.values(), *registration.sellers.values()]
    if (len(registration.buyers) < 2 or not 2 <= len(registration.sellers) <= 3
            or any(not name.strip() for name in organizations)
            or len({name.strip().casefold() for name in organizations}) != len(organizations)
            or len(set(replies)) != len(replies)):
        raise ValueError("Distinct partner confirmations required")


def report(folder: Path):
    registration = Registration.model_validate(read_unique(folder / "registration.json"))
    check_partners(registration)
    study = Study.model_validate(read_unique(folder / "study.json"))
    if (study.max_attempts != 1 or study.routing != "best_value"
            or study.primary != registration.primary
            or study.group_by_layout != registration.group_by_layout):
        raise ValueError("Unexpected policy")
    inputs = documents(folder / "documents.json")
    overhead = {k: Overhead.model_validate(v)
                for k, v in read_unique(folder / "overhead.json").items()}
    if list(inputs) != list(study.cases) or set(overhead) != set(inputs):
        raise ValueError("Case mismatch")
    # Also reject renamed copies of the published synthetic cohort.
    known = {" ".join(row["text"].split()) for row in cohort()[0].values()}
    known.update(" ".join(text.split()) for text in read_unique(FIXTURES / "invoices.json").values())
    for key, case in study.cases.items():
        text = " ".join(inputs[key]["text"].split())
        if (text in known or inputs[key]["layout"] != case.layout
                or set(case.attempts) != set(registration.sellers)):
            raise ValueError("Unexpected document, layout or seller")
        known.add(text)
    labels = {k: Label.model_validate(v)
              for k, v in read_unique(folder / "labels.json").items()}
    result = evaluate(study, labels, routing_overhead=overhead)
    route = result["routed"]
    # A direct observation and its routed replay represent the same attempt.
    wrong = sum(row["wrong"] for row in result["direct"])
    checks = dict(
        coverage_and_approval=result["sufficient_data"],
        competing_offers=result["competition"]["multiple_offers"] > 0,
        correct_releases=route["success"] > route["refund"],
        zero_wrong_releases=wrong == 0,
        comparison_passed=result["passed"],
    )
    return dict(buyers=len(registration.buyers), sellers=len(registration.sellers),
                observed_wrong_releases=wrong, checks=checks, passed=all(checks.values()), comparison=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        summary = report(args.directory)
    except (ValueError, TypeError, AttributeError, OSError, KeyError):
        parser.error("Check private registration, policy, documents, measurements and labels.")
    print(json.dumps(summary, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
