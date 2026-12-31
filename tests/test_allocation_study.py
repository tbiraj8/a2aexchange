import pytest

from backend.allocation_study import study, verify_allocation


def test_two_different_allocations_pass_and_equal_grand_totals_are_insufficient():
    assert study()["outcomes"] == {
        "first": "accepted", "alternative": "accepted", "double_count": "reused_invoice",
        "wrong_account": "account_mismatch", "wrong_subtotal": "amount_mismatch",
    }


def test_every_source_row_must_be_covered_once():
    payments = [dict(id="p", account="A", cents=100)]
    invoices = [dict(id="i", account="A", cents=100)]

    def check(proposal):
        return verify_allocation(payments, invoices, proposal)

    assert check(None) == check({}) == "payment_coverage"
    assert check({"p": []}) == "invalid_group"
    assert check({"p": [[]]}) == check({"p": ["unknown"]}) == "unknown_invoice"
    invoices.append(dict(id="j", account="A", cents=1))
    assert check({"p": ["i"]}) == "missing_invoice"
    assert check({"p": ["i", "j"]}) == "amount_mismatch"


@pytest.mark.parametrize("cents", [True, 1.0, 0, -1, "1"])
def test_malformed_buyer_records_stop_evaluation(cents):
    row = dict(id="p", account="A", cents=1)
    with pytest.raises(ValueError):
        verify_allocation([row], [dict(row, cents=cents)], {})
    with pytest.raises(ValueError):
        verify_allocation([row, row], [row], {})
