import asyncio
import json

import httpx
import pytest

from backend.collect_study import MODELS, collect, documents, fingerprint
from backend.study_inputs import cohort
from backend.study_report import report
from backend.validate_providers import Label, Study, evaluate


def test_collector_sends_only_text_to_local_model_and_resumes(tmp_path):
    model = next(iter(MODELS))
    output = tmp_path / "results.json"
    data = {"opaque-id": {"layout": "opaque-layout", "text": "synthetic source"}}
    calls = []

    def handle(req):
        assert req.url.host == "127.0.0.1"
        if req.url.path == "/api/generate":
            return httpx.Response(200, json={})
        calls.append(json.loads(req.content))
        assert b"opaque-" not in req.content
        assert calls[-1]["messages"][-1]["content"] == "synthetic source"
        return httpx.Response(200, json=dict(done=True, done_reason="stop", message=dict(
            content=json.dumps(dict(vendor="Vendor", invoice_id="F", total_cents=123, abstain=False))
        )))

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            await collect(client, data, model, output)
            await collect(client, data, model, output)
            data["opaque-id"]["text"] += " updated"
            with pytest.raises(ValueError, match="Checkpoint"):
                await collect(client, data, model, output)

    asyncio.run(check())
    assert len(calls) == 1
    assert "synthetic source" not in output.read_text()


def test_reject_duplicate_inputs_or_embedded_labels(tmp_path):
    path = tmp_path / "documents.json"
    row = dict(layout="form", text="data")
    for invalid in ({"a": row, "b": row}, {"a": dict(**row, total_cents=123)}):
        path.write_text(json.dumps(invalid))
        with pytest.raises(ValueError):
            documents(path)


def test_aggregate_report_is_blind_to_scoring_labels_during_selection(tmp_path):
    data, labels = cohort()
    folder = tmp_path / "attempts"
    folder.mkdir()
    (tmp_path / "documents.json").write_text(json.dumps(data))
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    for model in MODELS:
        results = {
            key: dict(status="delivered", result=result, elapsed_ms=123, tokens=[10, 2])
            for key, result in labels.items()
        }
        path = folder / (model.split(":")[0] + ".json")
        path.write_text(json.dumps(dict(fingerprint=fingerprint(data, model), results=results)))
    summary = report(tmp_path)
    assert summary["calls"] == 300 and summary["layout_counts"] == [20] * 5
    assert summary["single_attempt"]["routed"]["success"] == 100
    assert summary["single_attempt"]["routed"]["cost_per_success"] is None
    assert summary["with_retries"]["verdict"] == "insufficient_evidence"
    assert "PX-" not in json.dumps(summary) and "case-0" not in json.dumps(summary)
    labels["case-000"]["total_cents"] += 1
    (tmp_path / "labels.json").write_text(json.dumps(labels))
    scored = report(tmp_path)
    for provider in scored["diagnostics_by_index"]:
        assert provider["field_mismatches"] == dict(vendor=0, invoice_id=0, total_cents=1)
        assert provider["input_tokens"] == 1000 and provider["output_tokens"] == 200
    changed = scored["with_retries"]
    assert changed["selections_by_index"] == summary["with_retries"]["selections_by_index"]
    assert changed["routed"]["wrong"] == 1 and not changed["retried_orders"]
    results.pop("case-000")
    path.write_text(json.dumps(dict(fingerprint=fingerprint(data, model), results=results)))
    with pytest.raises(ValueError, match="Incomplete"):
        report(tmp_path)


@pytest.mark.parametrize("first_ms,second_ms,expected_calls,expected_success", [
    (1000, 1999, 2, 1),
    (1000, 2000, 2, 0),
    (2000, 500, 1, 0),
])
def test_retry_replay_accounts_for_refunds_time_and_cost(first_ms, second_ms, expected_calls, expected_success):
    label = Label(vendor="Test", invoice_id="Z", total_cents=1000)
    attempts = {
        "a": dict(quote=5, eta=1, elapsed_ms=first_ms, outcome="abstained",
                  result=None, released=False, cost_micros=20, review_seconds=0),
        "b": dict(quote=7, eta=1, elapsed_ms=second_ms, outcome="delivered",
                  result=label.model_dump(), released=True, cost_micros=40, review_seconds=0),
    }
    study = Study(approved_held_out=False, primary="cost", max_attempts=2, cases={
        "one": dict(layout="form", budget=10, deadline_seconds=3, attempts=attempts),
    })
    summary = evaluate(study, {"one": label})
    row = summary["routed"]
    assert row["submitted"] == 1 and row["attempts"] == expected_calls
    assert row["success"] == expected_success == summary["recovered_orders"]
    assert row["cost"] == (60 if expected_calls == 2 else 20)
    assert row["p95_ms"] == first_ms + (second_ms if expected_calls == 2 else 0)
    assert row["paid_credits"] == 6 * expected_success
    assert row["refunded_credits"] == row["offered_credits"] - row["paid_credits"]
    assert row["abstained"] == 1 and row["wrong"] == 0


def test_external_labels_cannot_stand_in_for_release_decisions(tmp_path):
    data = {"private": {"layout": "internal", "text": "confidential text"}}
    label = dict(vendor="Company", invoice_id="external", total_cents=12)
    (tmp_path / "documents.json").write_text(json.dumps(data))
    (tmp_path / "labels.json").write_text(json.dumps({"private": label}))
    (tmp_path / "attempts").mkdir()
    for model in MODELS:
        result = dict(status="delivered", elapsed_ms=500, result=label, tokens=None)
        (tmp_path / "attempts" / (model.split(":")[0] + ".json")).write_text(json.dumps(
            dict(fingerprint=fingerprint(data, model), results={"private": result})
        ))
    with pytest.raises(ValueError, match="observations"):
        report(tmp_path)
    obs = {model: dict(released=False, cost_micros=200, review_seconds=1) for model in MODELS}
    (tmp_path / "observations.json").write_text(json.dumps({"private": obs}))
    summary = report(tmp_path)
    assert summary["with_retries"]["routed"]["cost"] == 600
    assert summary["with_retries"]["routed"]["refund"] == 3
    assert summary["with_retries"]["routed"]["paid_credits"] == 0
    assert summary["with_retries"]["recovered_orders"] == 0
    assert summary["with_retries"]["passed"] is False
    assert not any(raw in json.dumps(summary) for raw in ("Company", "confidential text", "internal"))


def test_timeout_consumes_deadline_without_a_replacement_or_hidden_cost():
    label = Label(vendor="Example", invoice_id="F", total_cents=100)
    first = dict(quote=5, eta=1, elapsed_ms=3000, outcome="timeout",
                 result=None, released=False, cost_micros=50, review_seconds=1)
    second = dict(quote=6, eta=1, elapsed_ms=500, outcome="delivered",
                  result=label.model_dump(), released=True, cost_micros=30, review_seconds=0)
    study = Study(approved_held_out=False, primary="cost", max_attempts=2, cases={
        "x": dict(layout="A", budget=9, deadline_seconds=3, attempts={"a": first, "b": second}),
    })
    result = evaluate(study, {"x": label})
    assert result["routed"]["timeout"] == 1 and result["routed"]["cost"] == 50
    assert result["retried_orders"] == 0 and result["routed"]["paid_credits"] == 0


def test_interrupted_collection_skips_completed_invoices_after_restart(tmp_path):
    model = next(iter(MODELS))
    output = tmp_path / "partial.json"
    data = {key: {"layout": "A", "text": key} for key in ("first", "second")}
    calls = []

    def handle(req):
        if req.url.path == "/api/generate":
            return httpx.Response(200, json={})
        calls.append(json.loads(req.content)["messages"][-1]["content"])
        if len(calls) == 2:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json=dict(done=True, done_reason="stop", message=dict(
            content=json.dumps(dict(vendor="", invoice_id="", total_cents=0, abstain=True))
        )))

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with pytest.raises(RuntimeError, match="Resume"):
                await collect(client, data, model, output)
            assert list(json.loads(output.read_text())["results"]) == ["first"]
            await collect(client, data, model, output)

    asyncio.run(check())
    assert calls == ["first", "second", "second"]
    assert list(json.loads(output.read_text())["results"]) == list(data)
