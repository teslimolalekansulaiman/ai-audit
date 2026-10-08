"""The same amount, billed by two suppliers.

Two contractors each billed three milestones of identical value on the same
days - 9,641,250 of input tax a contractor - and nothing asked about it,
because duplicates were only looked for within one supplier. Whether the
milestones are one piece of work billed twice or two contracts priced alike is
a question about the work, and it is not answered here: not from the figures,
and not from two descriptions that both say "Milestone M4". The structure is
found, what is at stake is stated, and the contracts settle it.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.investigation.enums import RuleStatus
from app.investigation.flags import DEFINITIONS_BY_CODE, FLAG_OF_RULE
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, row

D = Decimal


def _line(n, supplier, number, when, net, vat, description="Milestone M4", currency="USD"):
    return row(
        number,
        row_number=n,
        counterparty_name=supplier,
        counterparty_tax_id=None,
        invoice_date=when,
        amount_excl_vat=D(net),
        vat_charged=D(vat),
        total_incl_vat=D(net) + D(vat),
        description=description,
        invoice_currency=currency,
    )


MILESTONES = [
    _line(2, "AA12", "2049", date(2025, 3, 20), "14531250", "2179687.50", "Milestone M4"),
    _line(3, "AA12", "2072", date(2025, 4, 9), "26568750", "3985312.50", "Milestone M5"),
    _line(4, "AA12", "2073", date(2025, 4, 9), "23175000", "3476250", "Milestone M6"),
    _line(5, "AA13", "AA/2025/00003", date(2025, 3, 16), "14531250", "2179687.50", "Milestone M4"),
    _line(6, "AA13", "AA/2025/00004", date(2025, 4, 1), "26568750", "3985312.50", "Milestone M5"),
    _line(7, "AA13", "AA/2025/00005", date(2025, 4, 9), "23175000", "3476250", "Milestone M6"),
]


def _outcome(lines):
    ctx = case(purchases=lines)
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == "PR-XSP-001"])]
    return found


class TestTheMilestones:
    def test_each_pair_is_found_with_what_it_puts_at_stake(self):
        outcome = _outcome(MILESTONES)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 3
        assert outcome.conditional_vat == D("9641250.00")

    def test_it_claims_no_tax(self):
        """The figures are the same; whether the work is, is not established."""
        assert _outcome(MILESTONES).vat_impact is None

    def test_what_each_line_says_is_shown_and_not_judged(self):
        found = _outcome(MILESTONES).exceptions
        assert all("Milestone" in exception.computed["as_described"] for exception in found)


class TestWhatItDoesNotAsk:
    def test_one_supplier_repeating_an_amount_is_the_duplicate_checks_question(self):
        same = [MILESTONES[0], _line(8, "AA12", "2050", date(2025, 3, 22), "14531250", "2179687.50")]
        assert _outcome(same).status is RuleStatus.PASSED

    def test_the_same_amount_a_year_apart_is_a_recurring_charge(self):
        apart = [MILESTONES[0], _line(8, "AA13", "X-1", date(2026, 3, 20), "14531250", "2179687.50")]
        assert _outcome(apart).status is RuleStatus.PASSED

    def test_two_currencies_are_two_amounts(self):
        other = _line(8, "AA13", "X-2", date(2025, 3, 21), "14531250", "2179687.50", currency="EUR")
        assert _outcome([MILESTONES[0], other]).status is RuleStatus.PASSED

    def test_amounts_below_materiality_are_not_put_side_by_side(self):
        small = [
            _line(2, "Landlord A", "R-1", date(2025, 3, 1), "1000", "150"),
            _line(3, "Landlord B", "R-2", date(2025, 3, 1), "1000", "150"),
        ]
        assert _outcome(small).status is RuleStatus.NOT_RUN

    def test_a_credit_note_is_not_a_billing(self):
        note = _line(8, "AA13", "CN-1", date(2025, 3, 21), "14531250", "2179687.50")
        note.original_invoice_number = "AA/2025/00003"
        assert _outcome([MILESTONES[0], note]).status is RuleStatus.PASSED


class TestTheFlagAsksForTheContracts:
    def test_it_raises_a_flag_whose_figure_is_conditional(self):
        flag = DEFINITIONS_BY_CODE[FLAG_OF_RULE["PR-XSP-001"]]
        assert flag.conditional_vat_condition
        assert {strategy.document_kind.value for strategy in flag.strategies} == {
            "CONTRACT",
            "PAYMENT_EVIDENCE",
        }
