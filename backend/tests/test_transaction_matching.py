"""Two populations of transactions, matched line by line or not at all.

§11 of the implementation specification:

    Matching must support composite keys and ambiguity. A column named
    invoice_number is not presumed unique. Return AMBIGUOUS_MATCH rather than
    silently choosing a candidate.

Every test below is really about that last clause. An engine that pairs off two
lines because they share a reference produces a difference of six hundred riyals
where the truth is that nobody knows which line the invoice belongs to, and the
six hundred is then carried into a reconciliation, into a finding, and into a
letter. The refusal to choose is the feature.

The anonymised register in this repository is the case that motivates it:
seventy-eight lines carrying fifty distinct references, one of them appearing
five times on lines differing in amount and date.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.rules.transactions import Line, MatchState, compare, normalise

pytestmark = pytest.mark.anyio


def line(
    reference: str,
    amount: str | None = "1000.00",
    vat: str | None = None,
    when: date | None = None,
    counterparty: str = "",
) -> Line:
    return Line(
        reference=reference,
        amount=Decimal(amount) if amount is not None else None,
        vat=Decimal(vat) if vat is not None else None,
        when=when,
        counterparty=counterparty,
    )


class TestWhatIsInOneAndNotTheOther:
    def test_a_reference_only_in_the_register_is_reported_as_such(self):
        result = compare([line("INV-1")], [])
        assert [p.state for p in result.pairs] == [MatchState.ONLY_LEFT]

    def test_a_reference_only_in_the_invoices_is_the_other_way(self):
        """Cleared but never booked, which is a different question entirely."""
        result = compare([], [line("INV-1")])
        assert [p.state for p in result.pairs] == [MatchState.ONLY_RIGHT]

    def test_both_are_counted_separately(self):
        result = compare([line("A"), line("B")], [line("B"), line("C")])
        assert len(result.only_left) == 1
        assert len(result.only_right) == 1
        assert len(result.matched) == 1

    def test_the_reading_names_the_populations_rather_than_left_and_right(self):
        result = compare([line("A")], [], left_label="The purchase register", right_label="Cleared invoices")
        assert "purchase register" in result.reading()

    def test_nothing_to_match_on_says_so(self):
        result = compare([], [])
        assert "nothing could be compared line by line" in result.reading()

    def test_a_line_carrying_no_reference_is_not_matched_on_an_empty_key(self):
        """Two blanks are not the same transaction."""
        result = compare([line("")], [line("")])
        assert result.pairs == []


class TestFieldsThatDisagree:
    def test_an_amount_difference_is_reported_with_both_sides(self):
        result = compare([line("A", "1000.00")], [line("A", "1100.00")])
        difference = result.matched[0].differences[0]
        assert difference.field == "amount"
        assert difference.left == Decimal("1000.00")
        assert difference.right == Decimal("1100.00")
        assert difference.delta == Decimal("-100.00")

    def test_a_vat_difference_too(self):
        result = compare([line("A", "1000.00", vat="150.00")], [line("A", "1000.00", vat="100.00")])
        assert [d.field for d in result.matched[0].differences] == ["vat"]

    def test_and_a_date(self):
        result = compare([line("A", when=date(2025, 3, 31))], [line("A", when=date(2025, 4, 1))])
        assert [d.field for d in result.matched[0].differences] == ["date"]

    def test_and_a_counterparty(self):
        result = compare(
            [line("A", counterparty="Gulf Fuel Services")],
            [line("A", counterparty="Yanbu Industrial Supply")],
        )
        assert [d.field for d in result.matched[0].differences] == ["counterparty"]

    def test_a_counterparty_differing_only_in_case_is_not_a_difference(self):
        result = compare(
            [line("A", counterparty="Gulf Fuel Services")],
            [line("A", counterparty="GULF FUEL SERVICES")],
        )
        assert result.matched[0].differences == ()

    def test_a_field_only_one_side_carries_produces_no_difference(self):
        """Rule 2: an extract with no VAT column has not disagreed about VAT."""
        result = compare([line("A", vat="150.00")], [line("A", vat=None)])
        assert [d.field for d in result.matched[0].differences] == []

    def test_lines_that_agree_are_marked_as_agreeing(self):
        result = compare([line("A", "1000.00")], [line("A", "1000.00")])
        assert result.matched[0].agrees is True

    def test_several_fields_can_differ_at_once(self):
        result = compare(
            [line("A", "1000.00", vat="150.00", counterparty="One")],
            [line("A", "1100.00", vat="165.00", counterparty="Two")],
        )
        assert {d.field for d in result.matched[0].differences} == {"amount", "vat", "counterparty"}


class TestTheKeyWidensBeforeItGivesUp:
    """§11's composite keys: a reference is not presumed to identify a line."""

    def test_a_repeated_reference_separated_by_amount_is_matched(self):
        register = [line("DUP", "500.00"), line("DUP", "900.00")]
        invoices = [line("DUP", "900.00"), line("DUP", "500.00")]
        result = compare(register, invoices)
        assert len(result.matched) == 2
        assert all(p.key_fields == ("reference", "amount") for p in result.matched)

    def test_and_the_pairing_says_it_took_two_fields(self):
        """So an auditor can see the reference alone was not enough."""
        result = compare([line("DUP", "500.00"), line("DUP", "900.00")], [line("DUP", "500.00")])
        matched = result.matched[0]
        assert matched.key_fields == ("reference", "amount")

    def test_a_unique_reference_is_matched_on_the_reference_alone(self):
        result = compare([line("A")], [line("A")])
        assert result.matched[0].key_fields == ("reference",)


class TestAmbiguityIsReportedRatherThanResolved:
    """The clause the whole module exists for."""

    def test_identical_lines_under_one_reference_are_ambiguous(self):
        register = [line("MISC/0001", "500.00"), line("MISC/0001", "500.00")]
        result = compare(register, [line("MISC/0001", "500.00")])
        assert [p.state for p in result.pairs] == [MatchState.AMBIGUOUS]

    def test_no_candidate_is_chosen(self):
        register = [line("MISC/0001", "500.00"), line("MISC/0001", "500.00")]
        result = compare(register, [line("MISC/0001", "500.00")])
        assert result.matched == []

    def test_every_candidate_is_carried_so_the_auditor_can_resolve_it(self):
        register = [line("MISC/0001", "500.00"), line("MISC/0001", "500.00")]
        result = compare(register, [line("MISC/0001", "500.00")])
        ambiguous = result.ambiguous[0]
        assert len(ambiguous.left) == 2
        assert len(ambiguous.right) == 1

    def test_it_says_why_rather_than_only_that(self):
        register = [line("MISC/0001", "500.00"), line("MISC/0001", "500.00")]
        result = compare(register, [line("MISC/0001", "500.00")])
        reason = result.ambiguous[0].reason
        assert "2 line(s)" in reason
        assert "amounts do not separate them" in reason

    def test_the_reading_refuses_in_the_auditors_terms(self):
        register = [line("MISC/0001", "500.00"), line("MISC/0001", "500.00")]
        result = compare(register, [line("MISC/0001", "500.00")])
        assert "would invent the answer" in result.reading()

    def test_a_partially_separable_reference_yields_both_outcomes(self):
        """Two lines the amount separates, two it does not. Both are reported."""
        register = [
            line("MIX", "100.00"),
            line("MIX", "200.00"),
            line("MIX", "200.00"),
        ]
        invoices = [line("MIX", "100.00"), line("MIX", "200.00")]
        result = compare(register, invoices)
        assert len(result.matched) == 1
        assert result.matched[0].left[0].amount == Decimal("100.00")
        assert len(result.ambiguous) == 1


class TestNoNumberingConventionIsAssumed:
    """Rule 1: no assumption about how this taxpayer numbers documents."""

    def test_a_reference_is_trimmed_and_upcased_and_nothing_else(self):
        assert normalise("  inv-001 ") == "INV-001"

    def test_leading_zeros_are_not_stripped(self):
        """INV-1 and INV-001 are two documents until somebody says otherwise."""
        result = compare([line("INV-001")], [line("INV-1")])
        assert result.matched == []
        assert len(result.only_left) == 1
        assert len(result.only_right) == 1

    def test_a_branch_prefix_is_not_stripped(self):
        result = compare([line("RUH/INV-1")], [line("INV-1")])
        assert result.matched == []

    def test_case_alone_does_not_separate_two_references(self):
        result = compare([line("inv-1")], [line("INV-1")])
        assert len(result.matched) == 1
