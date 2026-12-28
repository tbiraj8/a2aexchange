"""Join private local-model checkpoints and labels offline. Emit only aggregate metrics."""

import argparse
import json
from pathlib import Path
import sys

from pydantic import Field

from backend.collect_study import DEADLINE, MODELS, documents, fingerprint
from backend.study_inputs import cohort
from backend.validate_providers import Label, Strict, Study, evaluate, read_unique


class Observation(Strict):
    released: bool
    cost_micros: int = Field(ge=0)
    review_seconds: int = Field(ge=0)


class Measurement(Strict):
    status: str = Field(min_length=1)
    elapsed_ms: int = Field(ge=0)
    result: dict | None
    tokens: list[int] | None = Field(min_length=2, max_length=2)


def load_results(folder, data):
    providers = {}
    for model in MODELS:
        checkpoint = read_unique(folder / (model.split(":")[0] + ".json"))
        if checkpoint["fingerprint"] != fingerprint(data, model) or list(checkpoint["results"]) != list(data):
            raise ValueError("Incomplete or mismatched model checkpoint")
        providers[model] = {key: Measurement.model_validate(value)
                            for key, value in checkpoint["results"].items()}
    return providers


def build_study(data, providers, observations=None):
    # Never use the supplied scoring labels to authorize a simulated payment.
    # The built-in rehearsal has its own deterministic synthetic answer key.
    synthetic, answers = cohort()
    if observations is None and data != synthetic:
        raise ValueError("Other data requires explicit independent release observations")
    if observations is not None and set(observations) != set(data):
        raise ValueError("Missing or unexpected observations")
    cases = {}
    for key, document in data.items():
        if observations is not None and set(observations[key]) != set(MODELS):
            raise ValueError("Missing or unexpected provider observation")
        attempts = {}
        for model, (quote, eta) in MODELS.items():
            row = providers[model][key]
            outcome = row.status if row.status in ("delivered", "abstained", "timeout") else "error"
            if (outcome == "delivered") != (row.result is not None):
                raise ValueError("Only deliveries may contain fields")
            if observations is None:
                release = (row.elapsed_ms < DEADLINE * 1000 and row.result == answers[key]
                           and type(row.result["total_cents"]) is int)
                observed = Observation(released=release, cost_micros=0, review_seconds=0)
            else:
                observed = Observation.model_validate(observations[key][model])
            attempts[model] = dict(quote=quote, eta=eta, elapsed_ms=row.elapsed_ms,
                                   outcome=outcome, result=row.result, **observed.model_dump())
        cases[key] = dict(layout=document["layout"], budget=10, deadline_seconds=DEADLINE, attempts=attempts)
    # A local model replay alone cannot establish independent providers or consent.
    return Study(approved_held_out=False, primary="cost", group_by_layout=True, cases=cases)


def diagnostics(results, labels):
    # Count fields only on delivered responses. Abstentions and timeouts
    # are already reported as such and must not become three field errors.
    misses = {key: 0 for key in Label.model_fields}
    for key, row in results.items():
        if row.status != "delivered":
            continue
        for field, value in labels[key].model_dump().items():
            actual = row.result.get(field)
            if type(actual) is not type(value) or actual != value:
                misses[field] += 1
    usage = [row.tokens for row in results.values() if row.tokens is not None]
    return dict(delivered=sum(row.status == "delivered" for row in results.values()),
                field_mismatches=misses, calls_with_usage=len(usage),
                input_tokens=sum(pair[0] for pair in usage) if usage else None,
                output_tokens=sum(pair[1] for pair in usage) if usage else None)


def report(folder):
    data = documents(folder / "documents.json")
    providers = load_results(folder / "attempts", data)
    path = folder / "observations.json"
    observations = read_unique(path) if path.exists() else None
    study = build_study(data, providers, observations)
    labels = {k: Label.model_validate(v) for k, v in read_unique(folder / "labels.json").items()}
    runs = {}
    for limit in (1, 3):
        result = evaluate(study.model_copy(update={"max_attempts": limit}), labels)
        if observations is None:
            # Free local inference has unmeasured hardware and human costs.
            for row in [*result["direct"], result["routed"]]:
                for field in ("cost", "cost_per_success", "review", "review_per_job"):
                    row[field] = None
            result["primary"] = result["baseline_index"] = None
        runs[str(limit)] = result
    names = sorted(MODELS)
    return dict(
        source="synthetic" if data == cohort()[0] else "local_documents",
        release_source="synthetic_exact_check" if observations is None else "observations",
        model_order=names, calls=len(data) * len(names),
        diagnostics_by_index=[diagnostics(providers[name], labels) for name in names],
        budget_credits=10, deadline_seconds=DEADLINE,
        layout_counts=sorted(sum(c.layout == layout for c in study.cases.values())
                             for layout in {c.layout for c in study.cases.values()}),
        single_attempt=runs["1"], with_retries=runs["3"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        output = report(args.directory)
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        sys.exit("Check document, checkpoint, label and observation files. No report generated.")
    print(json.dumps(output, indent=2))
