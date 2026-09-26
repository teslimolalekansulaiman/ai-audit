"""A number recurring on a line-level register is the export's shape, not an error.

A school's sales register raised four Criticals saying invoices had been issued
more than once:

    INV/2025/04/0003   appears 3 times
    INV/2025/04/0004   appears 3 times
    INV/2025/04/0008   appears 2 times
    INV/2025/05/0005   appears 2 times

INV/2025/04/0003 is one invoice covering two pupils and a discount line. The
register is exported at line level - 55 rows carrying 49 distinct document
references - and on such a file a number recurring is what an invoice with more
than one thing on it looks like.

The check keyed on the invoice number alone, which cannot tell that from an
invoice issued twice. So it reported the ordinary case as the serious one, four
times, at Critical, on a register that ties to the return exactly.

The grain is not assumed here; it is read off the file. Rows sharing a reference
and disagreeing about something an invoice has one of - its date, its customer -
are two invoices wearing one number, which is an error on a register of any
shape. Rows agreeing about all of that and differing in what a line may differ
in are lines of one invoice. Rows identical in every field are a duplicate on an
invoice-grained register, and on a line-grained one they are two identical items
or one item entered twice and the register cannot say which - so there they are
reported and not concluded.
"""

from datetime import date
from decimal import Decimal

from app.investigation.enums import RuleStatus

from .spec_fixtures import case, outcome_of, row

#: The invoice that started it: two pupils and a discount, one number.
TUITION = "INV/2025/04/0003"


def _line(number: str, *, amount: str, description: str, **kwargs):
    value = Decimal(amount)
    return row(
        number,
        description=description,
        amount_excl_vat=value,
        vat_charged=value * Decimal("0.15"),
        total_incl_vat=value * Decimal("1.15"),
        **kwargs,
    )


def _multi_line_invoice():
    """One invoice, three lines: two pupils and the discount between them."""
    return [
        _line(TUITION, amount="10000.00", description="Primary tuition, pupil one"),
        _line(TUITION, amount="10000.00", description="Primary tuition, pupil two"),
        _line(TUITION, amount="-5000.00", description="Sibling discount 25%"),
    ]


class TestTheInvoiceThatStartedIt:
    def test_one_invoice_over_three_lines_is_not_three_invoices(self):
        assert outcome_of(case(sales=_multi_line_invoice()), "DUP-001").status is RuleStatus.PASSED

    def test_it_says_the_register_is_written_at_line_level(self):
        """Not a silence. The reader should be able to see what the check
        decided the file was, because the whole answer turns on it."""
        outcome = outcome_of(case(sales=_multi_line_invoice()), "DUP-001")
        assert outcome.metrics["register_grain"] == "line"
        assert outcome.metrics["references_on_several_rows"] == "1"

    def test_a_register_where_no_number_recurs_is_still_invoice_grained(self):
        rows = [
            _line("INV-0001", amount="1000.00", description="Tuition"),
            _line("INV-0002", amount="2000.00", description="Tuition"),
        ]
        outcome = outcome_of(case(sales=rows), "DUP-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["register_grain"] == "invoice"


class TestWhatIsStillAnError:
    def test_two_dates_under_one_number_are_two_invoices(self):
        rows = [
            _line(TUITION, amount="1000.00", description="Tuition", invoice_date=date(2025, 4, 3)),
            _line(TUITION, amount="1000.00", description="Tuition", invoice_date=date(2025, 5, 9)),
        ]
        outcome = outcome_of(case(sales=rows), "DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert "give different values for its date" in outcome.failures[0].description

    def test_a_differing_customer_is_not_read_as_a_conflict(self):
        """An invoice does have one customer, and the test still cannot use it.

        A register whose parties were substituted before it was sent carries a
        different one on every row - on the file that started this, every
        customer appeared exactly once because each row had been given its own
        name. Reading that as two invoices wearing one number reports the
        substitution and calls it the taxpayer, which is the finding this check
        was rewritten to stop making.
        """
        rows = [
            _line(
                TUITION,
                amount="10000.00",
                description="Pupil one",
                counterparty_tax_id="0001",
                counterparty_name="Row 1",
            ),
            _line(
                TUITION,
                amount="10000.00",
                description="Pupil two",
                counterparty_tax_id="0002",
                counterparty_name="Row 2",
            ),
        ]
        assert outcome_of(case(sales=rows), "DUP-001").status is RuleStatus.PASSED

    def test_an_invoice_grained_register_still_catches_the_same_line_twice(self):
        """Nothing in this file says its grain is the line, so an identical
        repeat is what it looks like: the same invoice recorded twice."""
        rows = [
            _line("INV-0001", amount="1000.00", description="Tuition"),
            _line("INV-0001", amount="1000.00", description="Tuition"),
        ]
        outcome = outcome_of(case(sales=rows), "DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert "is recorded 2 times" in outcome.failures[0].description


class TestWhatTheRegisterCannotSettle:
    def test_an_identical_repeat_on_a_line_level_register_is_reported_not_concluded(self):
        """Two identical items on one invoice and one item entered twice look
        exactly the same. Concluding either way invents a fact; reporting it is
        what the file supports."""
        rows = [
            *_multi_line_invoice(),
            _line("INV/2025/04/0009", amount="500.00", description="Uniform"),
            _line("INV/2025/04/0009", amount="500.00", description="Uniform"),
        ]
        outcome = outcome_of(case(sales=rows), "DUP-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["identical_repeats"] == "1"
        assert "reported and not concluded" in outcome.metrics["identical_repeats_not_settled"]


class TestThePurchaseSideKeepsWhatItHad:
    def test_two_suppliers_using_one_number_are_still_two_invoices(self):
        rows = [
            _line("1001", amount="1000.00", description="Goods", counterparty_tax_id="300000000000003"),
            _line("1001", amount="1000.00", description="Goods", counterparty_tax_id="300000000000103"),
        ]
        assert outcome_of(case(purchases=rows), "DUP-002").status is RuleStatus.PASSED

    def test_one_supplier_invoice_over_two_lines_is_not_two_claims(self):
        """What the old key got right by accident and for the wrong reason: it
        keyed on the gross, so two lines of different value missed each other.
        Two lines of the *same* value did not."""
        rows = [
            _line("1001", amount="600.00", description="Cement", counterparty_name="R"),
            _line("1001", amount="600.00", description="Sand", counterparty_name="R"),
        ]
        assert outcome_of(case(purchases=rows), "DUP-002").status is RuleStatus.PASSED

    def test_the_same_claim_twice_is_still_caught(self):
        rows = [
            _line("1001", amount="600.00", description="Cement", counterparty_name="R"),
            _line("1001", amount="600.00", description="Cement", counterparty_name="R"),
        ]
        assert outcome_of(case(purchases=rows), "DUP-002").status is RuleStatus.EXCEPTION


class TestTheOtherRegistryAsksTheSameQuestion:
    """And until now it had never been told the answer.

    Two rule registries both ask whether an invoice number recurs. Only one of
    them was taught to read the grain off the file. The other kept its original
    key - invoice number, counterparty and amount - which has no notion of
    grain at all, so one invoice covering two pupils at the same fee was two
    claims, at High, with VAT attached.

    Case 2 escaped it by accident rather than by looking: its customer names
    had been substituted per row, which made every line of every invoice unique
    and the check pass without examining anything. A guarantee enforced in one
    of two registries is not a guarantee, so the reading now lives in one place
    and both registries ask it.
    """

    def _rulebook(self, ctx, code: str):
        from app.rules.registry import get_rule

        rule = get_rule(code)
        assert rule is not None, f"{code} is not registered"
        return rule.evaluate(ctx)

    def test_the_invoice_that_started_it_passes_here_too(self):
        outcome = self._rulebook(case(sales=_multi_line_invoice()), "SR-DUP-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["register_grain"] == "line"

    def test_the_purchase_fixture_the_other_registry_blesses_passes_here(self):
        """The exact shape a spec-engine test calls correct. Run through this
        registry it came back EXCEPTION at High with SAR 90.00 of VAT."""
        rows = [
            _line("1001/R", amount="600.00", description="Cement", counterparty_name="Riyadh Supplies"),
            _line("1001/R", amount="600.00", description="Sand", counterparty_name="Riyadh Supplies"),
        ]
        assert self._rulebook(case(purchases=rows), "PR-DUP-001").status is RuleStatus.PASSED

    def test_two_invoices_wearing_one_number_are_still_an_error(self):
        rows = [
            _line(TUITION, amount="500.00", description="Tuition", invoice_date=date(2025, 4, 3)),
            _line(TUITION, amount="500.00", description="Tuition", invoice_date=date(2025, 5, 9)),
        ]
        outcome = self._rulebook(case(sales=rows), "SR-DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.exceptions[0].computed["disagree_about"] == "date"

    def test_the_same_invoice_twice_on_an_invoice_grained_file_is_still_an_error(self):
        rows = [
            _line("INV-9", amount="500.00", description="Tuition"),
            _line("INV-9", amount="500.00", description="Tuition"),
        ]
        outcome = self._rulebook(case(sales=rows), "SR-DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact == Decimal("75.00")

    def test_on_a_line_grained_file_identical_rows_are_counted_not_claimed(self):
        """Two identical items on one invoice look exactly like one item
        entered twice, and the register cannot tell them apart."""
        rows = _multi_line_invoice() + [
            _line("INV-9", amount="500.00", description="Tuition"),
            _line("INV-9", amount="500.00", description="Tuition"),
        ]
        outcome = self._rulebook(case(sales=rows), "SR-DUP-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["identical_repeats_not_settled"] == "1"

    def test_a_substituted_customer_no_longer_makes_the_check_pass_by_accident(self):
        """The sales key dropped the counterparty. On an anonymised export it
        made every line unique, so the check passed without looking - which is
        the false pass the engine exists to prevent, arrived at sideways."""
        rows = [
            _line(TUITION, amount="500.00", description="Tuition", counterparty_name="Customer 1"),
            _line(TUITION, amount="500.00", description="Tuition", counterparty_name="Customer 2"),
        ]
        outcome = self._rulebook(case(sales=rows), "SR-DUP-001")
        assert outcome.status is RuleStatus.EXCEPTION

    def test_the_two_registries_agree_about_one_file(self):
        """The property the shared reading exists to give. Whatever either says
        about a register, it cannot be the opposite of what the other says."""
        ctx = case(sales=_multi_line_invoice())
        spec = outcome_of(ctx, "DUP-001")
        rulebook = self._rulebook(ctx, "SR-DUP-001")
        assert spec.status.value == rulebook.status.value == "PASSED"
