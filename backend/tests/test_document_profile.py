"""What kind of file this is, established before anything judges its contents.

Two properties change the meaning of every finding on a register and no rule
can see either, because every rule looks at one row at a time. Both were found
by running a real anonymised export through the engine and reading 156
identical findings.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.rules.profile import ObservationKind, profile
from tests.spec_fixtures import case, row


def _anon(n: int = 20, **kwargs):
    """A register scrubbed the way a real one arrives: ids 1..n, names A, B, C."""
    return [
        row(
            f"PI-{i:04d}",
            counterparty_tax_id=str(i),
            counterparty_name=chr(65 + (i - 1) % 26),
            **kwargs,
        )
        for i in range(1, n + 1)
    ]


def _real(n: int = 20, **kwargs):
    return [
        row(
            f"PI-{i:04d}",
            counterparty_tax_id=f"3001234567{i:04d}"[:15],
            counterparty_name=f"Riyadh Trading Company {i}",
            **kwargs,
        )
        for i in range(1, n + 1)
    ]


def _observe(rows, purchases=True):
    ctx = case(purchases=rows) if purchases else case(sales=rows)
    return {o.kind: o for o in profile(ctx)}


class TestAnonymisedIdentifiers:
    def test_a_scrubbed_register_is_recognised(self):
        found = _observe(_anon())
        assert ObservationKind.ANONYMISED in found
        seen = found[ObservationKind.ANONYMISED]
        assert "replaced before the file was sent" in seen.statement
        assert seen.document is DocumentKind.PURCHASE_REGISTER

    def test_it_says_which_signals_it_saw(self):
        seen = _observe(_anon())[ObservationKind.ANONYMISED]
        assert "tax identifiers" in seen.statement
        assert "one- or two-letter codes" in seen.statement
        assert seen.detail["sequential"] == "yes"

    def test_a_real_register_is_not_flagged(self):
        assert ObservationKind.ANONYMISED not in _observe(_real())

    def test_one_scrubbed_column_is_enough(self):
        """A file may replace the identifiers and keep the names, or the reverse."""
        rows = [
            row(f"PI-{i}", counterparty_tax_id=str(i), counterparty_name=f"Real Supplier {i}")
            for i in range(1, 21)
        ]
        assert ObservationKind.ANONYMISED in _observe(rows)

    def test_a_handful_of_short_identifiers_is_not_a_scrubbed_file(self):
        """Below the prevalence threshold this is a few bad rows, which is what
        the rules are for - not a fact about the document."""
        rows = _real(18) + [
            row("PI-X", counterparty_tax_id="1", counterparty_name="Riyadh Trading Company X"),
            row("PI-Y", counterparty_tax_id="2", counterparty_name="Riyadh Trading Company Y"),
        ]
        assert ObservationKind.ANONYMISED not in _observe(rows)

    def test_it_explains_the_rules_it_makes_fire(self):
        seen = _observe(_anon())[ObservationKind.ANONYMISED]
        assert "DATA-010" in seen.qualifies
        assert "VAT-MATH-012" in seen.qualifies
        assert "about the substitution rather than about the taxpayer" in seen.consequence

    def test_too_few_rows_to_say_anything(self):
        assert profile(case(purchases=_anon(3))) == []


class TestSignConvention:
    def test_an_all_negative_register_is_reported_once(self):
        rows = [
            row(
                f"PI-{i}",
                amount_excl_vat=Decimal("-1000.00"),
                vat_charged=Decimal("-150.00"),
                total_incl_vat=Decimal("-1150.00"),
            )
            for i in range(20)
        ]
        seen = _observe(rows)
        assert ObservationKind.ALL_NEGATIVE in seen
        observation = seen[ObservationKind.ALL_NEGATIVE]
        assert "Every one of the 20 lines" in observation.statement
        assert "-23000.00" in observation.statement

    def test_it_refuses_to_guess_which_convention_it_is(self):
        """A sign convention and a file of reversals mean opposite things."""
        rows = [row(f"PI-{i}", total_incl_vat=Decimal("-1150.00")) for i in range(20)]
        observation = _observe(rows)[ObservationKind.ALL_NEGATIVE]
        assert "credit side by convention" in observation.consequence
        assert "entirely reversals" in observation.consequence
        assert "Confirm the convention" in observation.consequence

    def test_a_mixed_sign_register_reads_differently(self):
        """Mostly-negative is not a convention, and deserves more attention not less."""
        rows = [row(f"PI-{i}", total_incl_vat=Decimal("-1150.00")) for i in range(18)]
        rows += [row(f"PI-P{i}", total_incl_vat=Decimal("1150.00")) for i in range(2)]
        seen = _observe(rows)
        assert ObservationKind.MOSTLY_NEGATIVE in seen
        assert "is not a sign convention" in seen[ObservationKind.MOSTLY_NEGATIVE].consequence

    def test_an_ordinary_register_says_nothing_about_signs(self):
        assert not [k for k in _observe(_real()) if "NEGATIVE" in k]

    def test_a_few_credit_notes_are_not_a_sign_convention(self):
        rows = _real(18) + [row("CN-1", total_incl_vat=Decimal("-100.00"))]
        assert not [k for k in _observe(rows) if "NEGATIVE" in k]


class TestWhatItIsNot:
    def test_an_observation_is_not_an_exception(self):
        """It does not fire, does not block, and carries no VAT impact."""
        seen = _observe(_anon())[ObservationKind.ANONYMISED]
        assert not hasattr(seen, "severity")
        assert not hasattr(seen, "amount_sar")

    @pytest.mark.parametrize("kind", [DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER])
    def test_both_registers_are_profiled(self, kind):
        rows = _anon()
        ctx = (
            case(sales=rows)
            if kind is DocumentKind.SALES_REGISTER
            else case(purchases=rows)
        )
        found = profile(ctx)
        assert found and all(o.document is kind for o in found)

    def test_the_customer_side_is_named_as_customers(self):
        seen = {o.kind: o for o in profile(case(sales=_anon()))}
        assert "customer identifiers" in seen[ObservationKind.ANONYMISED].statement

    def test_an_empty_case_is_silent(self):
        assert profile(case()) == []

    def test_a_register_with_no_dates_still_profiles(self):
        rows = [row(f"PI-{i}", counterparty_tax_id=str(i), invoice_date=None) for i in range(1, 21)]
        assert ObservationKind.ANONYMISED in _observe(rows)

    def test_the_statement_reads_without_seeing_the_test(self):
        for observation in profile(case(purchases=_anon())):
            assert observation.statement.endswith(".")
            assert observation.consequence.endswith(".")
            assert date.today().isoformat() not in observation.statement


class TestAmbiguousReference:
    """Whether the reference every finding points at actually points at one row.

    Found the same way as the other two: a real register carried 78 lines under
    50 invoice numbers, one of them re-used five times across transactions with
    different amounts and dates. Every duplicate check passed, correctly, and
    nothing on the screen said that the pointer under every finding was
    ambiguous.
    """

    @staticmethod
    def _shared(distinct: int, total: int = 20):
        """A register whose references wrap round after `distinct` of them."""
        return [
            row(
                f"PI-{i % distinct:04d}",
                counterparty_tax_id="300012345600003",
                counterparty_name=f"Company {i}",
                amount_excl_vat=Decimal(f"{100 + i}.00"),
                invoice_date=date(2025, 1, 1 + (i % 28)),
            )
            for i in range(total)
        ]

    def test_a_register_reusing_its_references_is_reported(self):
        found = _observe(self._shared(distinct=5))
        assert ObservationKind.AMBIGUOUS_REFERENCE in found

    def test_a_register_with_one_reference_per_line_says_nothing(self):
        assert ObservationKind.AMBIGUOUS_REFERENCE not in _observe(_real(20))

    def test_a_single_repeated_reference_is_not_a_broken_register(self):
        """One number re-used is a taxpayer's slip. Half of them is a file that
        does not identify its rows, and only the second is worth a banner."""
        rows = [*_real(19), row("PI-0001", counterparty_name="Someone Else")]
        assert ObservationKind.AMBIGUOUS_REFERENCE not in _observe(rows)

    def test_it_names_the_worst_offender_and_counts_the_collisions(self):
        observation = _observe(self._shared(distinct=4, total=20))[
            ObservationKind.AMBIGUOUS_REFERENCE
        ]
        assert "4 distinct document references" in observation.statement
        assert observation.detail["distinct references"] == "4 of 20"
        assert observation.detail["extra lines behind a shared reference"] == "16"

    def test_it_says_what_this_costs_the_auditor(self):
        observation = _observe(self._shared(distinct=5))[ObservationKind.AMBIGUOUS_REFERENCE]
        assert "cannot be traced back to a single line" in observation.consequence

    def test_it_qualifies_the_duplicate_rules_rather_than_contradicting_them(self):
        """Those rules key on more than the number, so they are still right.

        What the observation adds is that "no duplicates" over a register whose
        references already collide is a narrower statement than it looks.
        """
        observation = _observe(self._shared(distinct=5))[ObservationKind.AMBIGUOUS_REFERENCE]
        assert "DUP-002" in observation.qualifies

    def test_too_few_rows_to_say_anything(self):
        assert ObservationKind.AMBIGUOUS_REFERENCE not in _observe(self._shared(1, total=3))

    def test_a_register_stating_no_references_at_all_is_not_accused(self):
        """Absent is the coverage report's business, not this one's."""
        rows = [row(None, counterparty_name=f"Company {i}") for i in range(20)]
        assert ObservationKind.AMBIGUOUS_REFERENCE not in _observe(rows)

    def test_it_reads_the_same_whatever_the_references_look_like(self):
        """Distinctness is counted, so the shape of the strings cannot change it."""
        latin = _observe(self._shared(distinct=5))
        arabic = _observe(
            [
                row(
                    f"فاتورة-{i % 5:04d}",
                    counterparty_name=f"شركة {i}",
                    amount_excl_vat=Decimal(f"{100 + i}.00"),
                )
                for i in range(20)
            ]
        )
        assert (ObservationKind.AMBIGUOUS_REFERENCE in latin) == (
            ObservationKind.AMBIGUOUS_REFERENCE in arabic
        )
