import json

import pytest

from backend.partner_study import report
from backend.study_inputs import cohort


def write(folder, name, value):
    (folder / f"{name}.json").write_text(json.dumps(value))


@pytest.fixture
def batch(tmp_path):
    documents, labels = cohort(seed=90210)
    registration = dict(
        buyers={"buyer_one": "ref1", "buyer_two": "ref2"},
        sellers={"seller_one": "ref3", "seller_two": "ref4"},
        primary="cost", group_by_layout=True, consent_ref="private-consent",
        independent_labels_ref="private-labels", independent_sellers_ref="private-sellers",
        preregistration_ref="private-plan", measurements_ref="private-cost",
    )
    cases = {}
    for i, (key, row) in enumerate(documents.items()):
        offers = {}
        for index, seller in enumerate(registration["sellers"]):
            cheap = i % 2 == index
            offers[seller] = dict(
                quote=2 if cheap else 10, eta=2, elapsed_ms=500, outcome="delivered",
                result=labels[key].copy(), released=True, cost_micros=80 if cheap else 120,
                review_seconds=8 if cheap else 12,
            )
        cases[key] = dict(layout=row["layout"], budget=10, deadline_seconds=30, attempts=offers)
    return dict(
        registration=registration, documents=documents, labels=labels,
        overhead={key: dict(cost_micros=10, review_seconds=1) for key in cases},
        study=dict(primary="cost", approved_held_out=True, group_by_layout=True, cases=cases),
    )


def run(tmp_path, batch):
    for name, data in batch.items():
        write(tmp_path, name, data)
    return report(tmp_path)


@pytest.mark.parametrize("primary,field", [("cost", "cost_micros"), ("review", "review_seconds")])
def test_exact_target_includes_exchange_overhead_and_redacts_references(tmp_path, batch, primary, field):
    batch["registration"]["primary"] = batch["study"]["primary"] = primary
    summary = run(tmp_path, batch)
    assert summary["passed"] and summary["comparison"]["improvement_percent"] == 10
    assert summary["comparison"]["routed"]["success"] == 100
    for value in ["private-", "buyer_one", "seller_two", "PX-", "case-000"]:
        assert value not in json.dumps(summary)
    batch["overhead"]["case-000"][field] += 1
    assert not run(tmp_path, batch)["passed"]


@pytest.mark.parametrize("seller", ["seller_one", "seller_two"])
def test_wrong_release_blocks_even_when_it_is_only_in_the_direct_observations(tmp_path, batch, seller):
    batch["study"]["cases"]["case-000"]["attempts"][seller]["result"]["total_cents"] += 1
    summary = run(tmp_path, batch)
    assert summary["observed_wrong_releases"] == 1
    assert not summary["passed"]


@pytest.mark.parametrize("invalid", [
    "same_org", "one_buyer", "missing_proof", "wrong_seller", "policy", "retry",
    "duplicate", "rehearsal", "missing_cost", "missing_label", "order",
])
def test_incomplete_or_inconsistent_inputs_are_rejected(tmp_path, batch, invalid):
    registration = batch["registration"]
    if invalid == "same_org":
        registration["buyers"] = {" SELLER_ONE ": "ref5", "buyer_two": "ref2"}
    elif invalid == "one_buyer":
        registration["buyers"].pop("buyer_two")
    elif invalid == "missing_proof":
        registration["measurements_ref"] = " "
    elif invalid == "wrong_seller":
        registration["sellers"]["other"] = registration["sellers"].pop("seller_one")
    elif invalid == "policy":
        batch["study"]["primary"] = "review"
    elif invalid == "retry":
        batch["study"]["max_attempts"] = 2
    elif invalid == "duplicate":
        batch["documents"]["case-001"]["text"] = batch["documents"]["case-000"]["text"].replace(" ", "  ")
    elif invalid == "rehearsal":
        batch["documents"]["case-000"]["text"] = cohort()[0]["case-000"]["text"]
    elif invalid == "missing_cost":
        batch["overhead"].pop("case-000")
    elif invalid == "missing_label":
        batch["labels"].pop("case-000")
    elif invalid == "order":
        batch["documents"] = dict(reversed(list(batch["documents"].items())))
    with pytest.raises(ValueError):
        run(tmp_path, batch)


@pytest.mark.parametrize("section,field", [
    ("registration", "consent_ref"),
    ("study", "approved_held_out"),
])
def test_omitted_approval_is_invalid_even_with_passing_results(tmp_path, batch, section, field):
    del batch[section][field]
    with pytest.raises(ValueError, match=field):
        run(tmp_path, batch)


@pytest.mark.parametrize("missing", ["approval", "coverage", "layouts", "payments"])
def test_missing_evidence_never_passes(tmp_path, batch, missing):
    if missing == "approval":
        batch["study"]["approved_held_out"] = False
    elif missing == "coverage":
        for data in [batch["study"]["cases"], batch["labels"], batch["documents"], batch["overhead"]]:
            data.pop("case-099")
    elif missing == "layouts":
        for data in [batch["study"]["cases"], batch["documents"]]:
            for row in data.values():
                row["layout"] = "one"
    elif missing == "payments":
        for case in batch["study"]["cases"].values():
            for attempt in case["attempts"].values():
                attempt["released"] = False
    assert not run(tmp_path, batch)["passed"]


@pytest.mark.parametrize("field", ["vendor", "invoice_id"])
def test_matching_blank_labels_cannot_count_as_correct(tmp_path, batch, field):
    batch["labels"]["case-000"][field] = " \t"
    for attempt in batch["study"]["cases"]["case-000"]["attempts"].values():
        attempt["result"][field] = " \t"
    with pytest.raises(ValueError):
        run(tmp_path, batch)


def test_unmatched_submission_still_includes_exchange_work(tmp_path, batch):
    for seller in batch["study"]["cases"]["case-000"]["attempts"].values():
        seller.update(quote=11, elapsed_ms=None, result=None, released=False,
                      outcome="missing", cost_micros=0, review_seconds=0)
    result = run(tmp_path, batch)["comparison"]["routed"]
    assert result["unmatched"] == 1
    assert result["cost"] == 99 * 80 + 100 * 10
    assert result["review"] == 99 * 8 + 100


def test_invalid_input_never_prints_private_values(tmp_path, batch, monkeypatch, capsys):
    from backend.partner_study import main

    batch["registration"]["primary"] = "private-value"
    write(tmp_path, "registration", batch["registration"])
    monkeypatch.setattr("sys.argv", ["partner-study", str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    out, err = capsys.readouterr()
    assert not out and "private-value" not in err
