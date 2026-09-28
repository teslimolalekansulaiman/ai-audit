"""A figure the engine summed out of the VAT column may be called tax.

Predicted and left unfixed when the return's boxes were given a basis, and it
came back on the next question: "tell me about the validation of all the
documents" was withheld because the answer called 234,782.61 and 453,749.56 tax.
Both were measured - the engine's own sum of a VAT column - and `check_basis`
matches a figure by value against whatever the *snapshot* says that value
measures. A rule result carries its amount under no basis at all, so a measured
VAT figure colliding in value with one inherited its silence.

`measure` is the only thing in a position to say what it summed. It names a
column of a named document, and `vat_charged` is the VAT while `amount_excl_vat`
is the consideration it was charged on - the column's definition, not its name,
which is the distinction `Basis` turns on.

TAX is stated only where a column can be nothing else. The guard's asymmetry
decides the rest: a consideration called tax overstates the taxpayer's exposure
several fold, and a tax figure described too cautiously costs an adjective. So
customs duty - a tax, and not VAT - and a trial balance column, which is
whatever its account is, are left unstated on purpose.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai.context import Basis
from app.ai.tools import _FIELD_BASIS, _measured_bases
from app.probes.spec import ProbeField, ProbeShape


def _probe(measure: ProbeField, shape: ProbeShape = ProbeShape.SUM) -> SimpleNamespace:
    return SimpleNamespace(measure=measure, shape=shape)


class TestWhatTheColumnSettles:
    @pytest.mark.parametrize(
        "field",
        [ProbeField.VAT_CHARGED, ProbeField.IMPORT_VAT, ProbeField.NON_RECOVERABLE_AMOUNT],
    )
    def test_a_vat_column_is_tax(self, field: ProbeField) -> None:
        assert _measured_bases(_probe(field))["measures"]["measured"] == Basis.TAX.value

    @pytest.mark.parametrize(
        "field",
        [ProbeField.AMOUNT_EXCL_VAT, ProbeField.TOTAL_INCL_VAT, ProbeField.CUSTOMS_VALUE],
    )
    def test_a_consideration_is_a_base(self, field: ProbeField) -> None:
        """`total_incl_vat` carries VAT inside it and is still not the tax, which
        is the only claim being made about it."""
        assert _measured_bases(_probe(field))["measures"]["measured"] == Basis.BASE.value

    @pytest.mark.parametrize(
        "field",
        [ProbeField.DEPOSIT_AMOUNT, ProbeField.WITHDRAWAL_AMOUNT, ProbeField.RUNNING_BALANCE],
    )
    def test_what_moved_through_an_account_is_a_movement(self, field: ProbeField) -> None:
        assert _measured_bases(_probe(field))["measures"]["measured"] == Basis.MOVEMENT.value


class TestWhatIsDeliberatelyNotSaid:
    def test_customs_duty_is_a_tax_and_is_not_vat(self) -> None:
        """Calling it tax here would overstate a VAT exposure, so it is named and
        left unstated rather than omitted - omission reads as an oversight."""
        assert _FIELD_BASIS[ProbeField.CUSTOMS_DUTY.value] is Basis.UNSTATED

    @pytest.mark.parametrize(
        "field",
        [ProbeField.PERIOD_DEBIT, ProbeField.CLOSING_CREDIT, ProbeField.OPENING_DEBIT],
    )
    def test_a_trial_balance_column_is_whatever_its_account_is(self, field: ProbeField) -> None:
        assert _FIELD_BASIS[field.value] is Basis.UNSTATED

    def test_no_column_is_called_tax_that_could_be_something_else(self) -> None:
        """The whole safety of this. Anything arguable leaves the guard exactly
        as strict as it was, and only an unambiguous VAT column relaxes it."""
        named_tax = {field for field, basis in _FIELD_BASIS.items() if basis is Basis.TAX}
        assert named_tax == {
            ProbeField.VAT_CHARGED.value,
            ProbeField.IMPORT_VAT.value,
            ProbeField.NON_RECOVERABLE_AMOUNT.value,
        }


class TestOnlyMoneyGetsABasis:
    def test_a_count_states_nothing(self) -> None:
        assert _measured_bases(_probe(ProbeField.INVOICE_NUMBER, ProbeShape.COUNT)) == {}

    def test_a_share_labels_the_amount_but_not_the_ratio(self) -> None:
        """`measured` on a share is a proportion. A basis on it would put a
        vocabulary for money onto a number that is not money."""
        measures = _measured_bases(_probe(ProbeField.VAT_CHARGED, ProbeShape.SHARE))["measures"]
        assert measures == {"amount_matched": Basis.TAX.value}

    def test_a_comparison_labels_the_side_it_summed_and_not_the_difference(self) -> None:
        measures = _measured_bases(_probe(ProbeField.VAT_CHARGED, ProbeShape.COMPARE))["measures"]
        assert "measured" not in measures
        assert measures["amount_matched"] == Basis.TAX.value

    def test_a_field_that_is_not_money_is_absent_rather_than_unstated(self) -> None:
        """UNSTATED means nobody recorded what a money figure measures. An
        invoice number is not money, and saying UNSTATED of it would be a claim."""
        for field in (ProbeField.INVOICE_DATE, ProbeField.COUNTERPARTY_NAME, ProbeField.VAT_RATE):
            assert field.value not in _FIELD_BASIS


def test_the_guard_reads_what_measure_states() -> None:
    """End to end over the convention: a measured VAT figure is admitted as tax."""
    from app.ai.guards import declared_bases

    result = {
        "measured_question": "sum of vat_charged on the sales register",
        "measured": "234782.61",
        "amount_matched": "234782.61",
        **_measured_bases(_probe(ProbeField.VAT_CHARGED)),
    }
    found = dict(declared_bases([result]))
    assert found["234,782.61"] is Basis.TAX
