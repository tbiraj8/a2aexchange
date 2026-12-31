"""The downloadable seller must work without exchange modules or an answer key."""

import json
from pathlib import Path
import subprocess
import sys

from backend.starters import seller


def test_counter_does_not_disclose_the_floor():
    def respond(kind, **payload):
        return seller.reply(dict(kind=kind, payload=payload), quote=8, floor=7, eta=5)

    assert respond("quote.request") == {"type": "offer", "credits": 8, "eta": 5}
    assert respond("counter", credits=7) == {"type": "decision", "accept": True}
    assert respond("counter", credits=6) == {"type": "decision", "accept": False}
    assert respond("award", assignment_id="a") == {"type": "ack", "assignment_id": "a"}


def test_seller_reads_only_inline_synthetic_invoices():
    examples = json.loads((Path(__file__).parent / "fixtures" / "invoices.json").read_text())

    def deliver(**payload):
        prompt = dict(kind="input", payload=dict(assignment_id="a", **payload))
        return seller.reply(prompt, quote=8, floor=7, eta=5)

    assert deliver(document=examples["demo-01"]) == {
        "type": "delivery",
        "assignment_id": "a",
        "result": dict(schema_version="invoice.extract.v1", currency="USD",
                       vendor="Maple Wire", invoice_id="INV-1001", total_cents=1734),
    }
    assert deliver(document=examples["demo-01"].replace("\n", "\r\n")) == deliver(document=examples["demo-01"])
    assert deliver(document="unrecognized")["result"] == {}
    assert deliver(private_input=True)["result"] == {}
    assert deliver(private_input=True, document=examples["demo-01"])["result"] == {}


def test_standalone_seller_refuses_remote_http_before_authentication(tmp_path):
    script = tmp_path / "seller.py"
    script.write_bytes(Path(seller.__file__).read_bytes())
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(script)],
        env=dict(AGENT_ID="trial:seller", TOKEN="example-key", EXCHANGE_URL="http://example.invalid/api"),
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode != 0 and "HTTPS" in result.stderr
    assert "example-key" not in result.stderr + result.stdout


def test_retry_after_accepts_dates_and_falls_back_on_invalid_hints(monkeypatch):
    monkeypatch.setattr(seller.time, "time", lambda: 1.5)
    assert seller.retry_seconds("Thu, 01 Jan 1970 00:00:10 GMT") == 9
    assert seller.retry_seconds("Thu, 01 Jan 1970 00:00:00 GMT") == 0
    assert seller.retry_seconds(" 5 ") == 5
    assert seller.retry_seconds("9999") == 300
    assert seller.retry_seconds("9" * 5000) == 300
    assert seller.retry_seconds("0" * 5000 + "8") == 8
    for bad in (None, "", "tomorrow", "-1"):
        assert seller.retry_seconds(bad) == 0
