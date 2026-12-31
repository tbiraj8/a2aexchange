"""Task-specific checks stay separate from negotiation and credit transfers."""

from dataclasses import dataclass
from typing import Callable

from backend.policies import answers, verify, verify_invariant
from backend.registry import SKILL


@dataclass(frozen=True)
class Task:
    modes: tuple[str, ...]
    check: Callable[[str, dict | None, str], list[dict]]
    verifier_version: str
    review_seconds: int
    has_key: Callable[[str], bool]


def invoice_checks(key, result, mode):
    expected = answers().get(key)
    if expected is not None:
        checks = verify(dict(expected, currency="USD", schema_version=SKILL), result)
    elif mode == "review":
        checks = verify_invariant(result)
        checks = [c for c in checks if c["field"] in ("vendor", "invoice_id", "total_cents")]
        checks.extend(verify(dict(currency="USD", schema_version=SKILL), result))
    else:
        return [dict(field="answer_key", ok=False)]
    if not isinstance(result, dict) or set(result) - {c["field"] for c in checks}:
        checks.append(dict(field="schema", ok=False))
    return checks


TASKS = {
    SKILL: Task(
        modes=("answer_key", "review"),
        check=invoice_checks,
        verifier_version="usd.v1",
        review_seconds=900,
        has_key=lambda key: key in answers(),
    )
}
