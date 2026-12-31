"""Prepare a redacted, deterministic replay for local and static dashboards."""
import json
from typing import Protocol

from backend.policies import answers, FIXTURES, responses, SELLERS, verify


class Extractor(Protocol):
    def extract(self, invoice_id: str, document: str) -> tuple[dict | None, int | None]:
        """Return extracted fields and elapsed seconds, or (None, None) on timeout."""
        ...


class RecordedExtractor:
    def __init__(self, overrides, eta):
        self.overrides = overrides
        self.eta = eta

    def extract(self, invoice_id, document):
        if self.overrides.get("missing"):
            return None, None
        fields = responses()[invoice_id].copy()
        if self.overrides.get("wrong_total"):
            fields["total_cents"] += 1
        return fields, self.overrides.get("elapsed", self.eta)


def score(extractor: Extractor, invoice_id, document):
    fields, elapsed = extractor.extract(invoice_id, document)
    failures = ["missing"] if fields is None else [
        check["field"] for check in verify(answers()[invoice_id], fields) if not check["ok"]
    ]
    return dict(elapsed=elapsed, failures=failures)


def build_replay():
    profiles = json.loads((FIXTURES / "provider_profiles.json").read_text())
    invoices = json.loads((FIXTURES / "invoices.json").read_text())
    providers = []
    for sid, name, quote, default_eta in SELLERS:
        profile = profiles[sid]
        cases = {}
        for key, document in invoices.items():
            options = profile["overrides"].get(key, {})
            if options.get("unavailable"):
                cases[key] = None
                continue
            eta = options.get("eta", default_eta)
            result = score(RecordedExtractor(options, eta), key, document)
            cases[key] = dict(eta=eta, **result)
        providers.append(dict(id=sid, name=name, quote=quote,
                              costCents=profile["cost_cents"], cases=cases))
    return dict(version="synthetic-v1", invoices=list(invoices), providers=providers)


if __name__ == "__main__":
    print(json.dumps(build_replay(), indent=2))
