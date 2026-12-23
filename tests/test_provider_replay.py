import json

from backend.provider_replay import build_replay, score


def test_export_contains_scores_without_invoice_fields():
    data = build_replay()
    assert len(data["invoices"]) == 10
    for provider in data["providers"]:
        assert list(provider["cases"]) == data["invoices"]
        for sample in provider["cases"].values():
            if sample is not None:
                assert set(sample) == {"eta", "elapsed", "failures"}
    assert "Maple Wire" not in json.dumps(data)


def test_extractor_receives_document_and_id_only():
    class EmptyExtractor:
        def extract(self, invoice_id, document):
            assert (invoice_id, document) == ("demo-01", "input")
            return {}, 2

    result = score(EmptyExtractor(), "demo-01", "input")
    assert set(result["failures"]) == {"vendor", "invoice_id", "total_cents"}


def test_missing_fields_with_elapsed_time_fails_score():
    class AbstainingExtractor:
        def extract(self, invoice_id, document):
            return None, 3

    result = score(AbstainingExtractor(), "demo-01", "input")
    assert result["elapsed"] == 3
    assert result["failures"] == ["missing"]
