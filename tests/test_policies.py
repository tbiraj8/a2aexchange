"""Offline unit tests for pluggable verifiers, canonical matching, and shared vectors."""

import json
from pathlib import Path
import unittest

from backend.policies import (
    CANONICALIZATION_VERSION,
    SELLERS,
    VERIFIER_VERSION,
    canonicalize_invoice_id,
    canonicalize_vendor,
    negotiate,
    run_verifier,
    verify_canonical,
    verify_invariant,
)

VECTORS = json.loads(
    (Path(__file__).resolve().parent / "fixtures/contract_vectors.json").read_text()
)


class CanonicalMatchingTests(unittest.TestCase):
    def test_benign_formatting_variations_pass_with_reason(self):
        expected = dict(vendor="Maple Wire", invoice_id="INV-1001", total_cents=1734)
        actual = dict(
            vendor="  maple wire, LLC.  ",
            invoice_id="#inv 1001",
            total_cents=1734,
        )
        checks = verify_canonical(expected, actual)
        self.assertTrue(all(c["ok"] for c in checks))
        by_field = {c["field"]: c for c in checks}
        self.assertEqual(by_field["vendor"]["rule_version"], CANONICALIZATION_VERSION)
        self.assertEqual(by_field["vendor"]["raw_actual"], actual["vendor"])
        self.assertEqual(by_field["vendor"]["canonical_actual"], "maple wire")
        self.assertIn("canonical match", by_field["vendor"]["reason"])
        self.assertEqual(by_field["invoice_id"]["canonical_actual"], "INV-1001")
        self.assertEqual(by_field["total_cents"]["reason"], "exact integer match")

    def test_real_mismatches_and_one_cent_diff_fail(self):
        expected = dict(vendor="Maple Wire", invoice_id="INV-001", total_cents=1734)
        for bad in [
            dict(expected, total_cents=1735),
            dict(expected, total_cents=True),
            dict(expected, total_cents=1734.0),
            dict(expected, vendor="Pine Wire LLC"),
            dict(expected, invoice_id="INV-1"),
            dict(expected, vendor=123),
        ]:
            checks = verify_canonical(expected, bad)
            self.assertFalse(all(c["ok"] for c in checks))
            failed = [c for c in checks if not c["ok"]]
            self.assertTrue(all(c["reason"] for c in failed))

    def test_helpers_preserve_leading_zeros_and_strip_legal_suffixes(self):
        self.assertEqual(canonicalize_vendor("Northwind & Sons, Inc."), "northwind and sons")
        self.assertEqual(canonicalize_vendor("Acme Corp. LLC"), "acme")
        self.assertEqual(canonicalize_invoice_id("  #inv_001 "), "INV-001")
        self.assertNotEqual(
            canonicalize_invoice_id("INV-001"),
            canonicalize_invoice_id("INV-1"),
        )

    def test_unicode_vendor_preserved_and_conflicting_suffixes_fail(self):
        import unicodedata

        self.assertEqual(canonicalize_vendor("Café Müller, GmbH"), "café müller gmbh")
        nfd = unicodedata.normalize("NFD", "Café Müller")
        nfc = unicodedata.normalize("NFC", "Café Müller")
        self.assertEqual(canonicalize_vendor(nfd), canonicalize_vendor(nfc))
        self.assertTrue(
            all(
                c["ok"]
                for c in verify_canonical(
                    dict(vendor="Société Générale", invoice_id="INV-1", total_cents=100),
                    dict(vendor="société   générale", invoice_id="INV-1", total_cents=100),
                )
            )
        )
        for exp_vendor, act_vendor in [
            ("Acme Corp", "Acme Corporation"),
            ("Acme Corp LLC", "Acme Corp"),
        ]:
            self.assertTrue(
                all(
                    c["ok"]
                    for c in verify_canonical(
                        dict(vendor=exp_vendor, invoice_id="INV-1", total_cents=100),
                        dict(vendor=act_vendor, invoice_id="INV-1", total_cents=100),
                    )
                ),
                (exp_vendor, act_vendor),
            )
        checks = verify_canonical(
            dict(vendor="Acme LLC", invoice_id="INV-1", total_cents=100),
            dict(vendor="Acme Inc.", invoice_id="INV-1", total_cents=100),
        )
        vendor_check = next(c for c in checks if c["field"] == "vendor")
        self.assertFalse(vendor_check["ok"])
        self.assertIn("conflicting legal suffix", vendor_check["reason"])
        multi = verify_canonical(
            dict(vendor="Acme LLC Corp", invoice_id="INV-1", total_cents=100),
            dict(vendor="Acme Inc Corp", invoice_id="INV-1", total_cents=100),
        )
        multi_vendor = next(c for c in multi if c["field"] == "vendor")
        self.assertFalse(multi_vendor["ok"])
        self.assertIn("llc vs inc", multi_vendor["reason"])


class InvariantVerifierTests(unittest.TestCase):
    def test_valid_invariant_payload_passes(self):
        payload = {
            "vendor": "Maple Wire",
            "invoice_id": "INV-1001",
            "currency": "USD",
            "issue_date": "2026-12-22",
            "line_items": [{"amount_cents": 1000}, {"amount_cents": 500}],
            "tax_cents": 234,
            "total_cents": 1734,
        }
        checks = run_verifier("invariant", payload)
        self.assertTrue(checks and all(c["ok"] for c in checks))

    def test_invalid_invariant_payloads_fail(self):
        base = {
            "vendor": "Maple Wire",
            "invoice_id": "INV-1001",
            "currency": "USD",
            "issue_date": "2026-12-22",
            "line_items": [{"amount_cents": 1000}, {"amount_cents": 500}],
            "tax_cents": 234,
            "total_cents": 1734,
        }
        for bad in [
            None,
            dict(base, vendor="   "),
            dict(base, invoice_id=""),
            dict(base, currency="usd"),
            dict(base, issue_date="2026-13-40"),
            dict(base, total_cents=1735),
            dict(base, total_cents=True),
            dict(base, line_items=[]),
            dict(base, line_items=[{"amount_cents": -1}]),
            dict(base, tax_cents=1.5),
        ]:
            checks = verify_invariant(bad)
            self.assertFalse(all(c["ok"] for c in checks))

    def test_run_verifier_modes_and_version(self):
        self.assertEqual(VERIFIER_VERSION, "v1")
        expected = dict(vendor="Maple Wire", invoice_id="INV-1001", total_cents=1734)
        self.assertTrue(
            all(
                c["ok"]
                for c in run_verifier(
                    "answer_key",
                    dict(expected, vendor="Maple Wire LLC"),
                    expected=expected,
                    canonical=True,
                )
            )
        )
        with self.assertRaises(ValueError):
            run_verifier("answer_key", expected, expected=None)
        with self.assertRaises(ValueError):
            run_verifier("unknown_mode", expected)

    def test_tax_cents_without_line_items_is_checked_against_total(self):
        ok_payload = {
            "vendor": "Maple Wire",
            "invoice_id": "INV-1001",
            "tax_cents": 234,
            "total_cents": 1734,
        }
        self.assertTrue(all(c["ok"] for c in verify_invariant(ok_payload)))
        bad_payload = dict(ok_payload, tax_cents=1735)
        self.assertFalse(all(c["ok"] for c in verify_invariant(bad_payload)))
        neg_payload = dict(ok_payload, tax_cents=-1)
        self.assertFalse(all(c["ok"] for c in verify_invariant(neg_payload)))


class ContractVectorTests(unittest.TestCase):
    def test_negotiate_matches_shared_contract_vectors(self):
        for vector in VECTORS["matching_and_settlement"]:
            bids = [
                dict(id=sid, name=name, quote=quote, eta=eta, expired=False)
                for sid, name, quote, eta in SELLERS
            ]
            remaining = vector["deadline_seconds"] - int(
                vector["deadline_seconds"] > 10
            )
            winner = negotiate(bids, vector["budget"], remaining)
            if vector["expected_seller"] is None:
                self.assertIsNone(winner, vector["name"])
            else:
                self.assertIsNotNone(winner, vector["name"])
                self.assertEqual(winner["id"], vector["expected_seller"], vector["name"])
                self.assertEqual(
                    winner["counter"], vector["expected_credits"], vector["name"]
                )
