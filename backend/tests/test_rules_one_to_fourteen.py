"""Rules 1 to 14 of the schedule, each as the schedule states it.

The sales analysis and the purchase analysis, which are the two documents an
audit opens with. Rules 6, 7, 15 and 16 are tested in
``test_rules_six_seven_fifteen_sixteen.py`` and are not repeated here; what this
covers is the other twelve.

The checks themselves have been tested since they were written. What was not
tested is the claim this file makes: that *this* check answers *that* numbered
row, with the action the row states. A platform can hold a hundred correct
checks and still not answer the schedule - the failure is silent, because every
individual check passes - and an auditor asked to defend "rule 11" cannot point
at a screen that never names it.

Two rows are answered by a module rather than by a rule, and are asserted that
way. "Compare all fields requested in the information request notice with all
fields received in the report" is rules 2 and 9, and it is the completeness
comparison: there is no rule to run because the question is about an exchange of
documents rather than about a row. Its checks declare themselves - see
:mod:`app.rules.declared` - so the roster reads them from the declaration
rather than from a sentence typed in here.

Rules 13 and 14 were two rows and one check until recently, and the shape of
the fix is worth stating because the obvious fix was the wrong one.

The schedule splits them by direction and gives them different reasons: an
invoice dated *after* the period is input tax deducted before the tax point
arose, and one dated *before* it carries the schedule's own stated risk that the
same invoice was deducted in the earlier period as well. ``PR-PER-001`` reported
both as one population - "N invoice(s) dated outside the period" - with one
note, "may be a timing difference", that named neither risk. An auditor asked to
demonstrate rule 13 and an auditor asked to demonstrate rule 14 were shown the
same row, and the only thing distinguishing them was a date the reader had to
compare against the period themselves.

It is one check still. Two would have been the obvious move and would have been
wrong: the consolidation layer groups findings by the shape of their own
sentence, not by rule code, so wording the two sides differently is what makes
them arrive as two causes - which is what the schedule asks for and what rule 4
of the working rules requires. A second registered check would have bought the
same outcome at the cost of a second row on every clean register.

So the summary names both counts, and each line carries which side it fell on
and why that side matters. The reasons differ by register as well as by
direction: the two purchase reasons are the schedule's own, and the sales ones
are stated as questions about which period should carry the supply, because
that is all a sales register supports. Inventing a sales consequence to match
the purchase one would be inventing a rule the schedule does not state.

One part was already right before any of this and is tested as such. Where
*every* dated line falls outside the period, the check hands off to a different
answer altogether - the register and the case do not describe the same quarter -
and that one does say how the file sits against the period. It is not rules 13
and 14: it is a statement about which quarter the file covers rather than about
any line in it.
"""

from datetime import date
from decimal import Decimal

import pytest

import app.rules  # noqa: F401 - registers every rule
from app.domain.rule_schedule import row as schedule_row
from app.investigation import completeness
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import case, context, register, row, vat_return

D = Decimal

#: Which check answers which numbered row. Both halves matter: a row answered by
#: the wrong check cites the wrong article, and a row answered by nothing is a
#: question the platform does not ask however many checks it runs.
ANSWERS: dict[str, tuple[str, ...]] = {
    "1": ("RC-SAL-001",),
    "3": ("SR-STR-001", "SR-CMP-001", "SR-CMP-002", "SR-CMP-003"),
    "4": ("SR-RAT-001", "SR-ARI-001"),
    "5": ("SR-SEQ-001",),
    "8": ("RC-PUR-001",),
    "10": ("PR-STR-001", "PR-CMP-001", "PR-CMP-002", "PR-CMP-003"),
    "11": ("PR-RAT-001", "PR-ARI-001"),
    "12": ("PR-DUP-001",),
    "13": ("PR-PER-001",),
    "14": ("PR-PER-001",),
}

#: The two rows answered by the completeness comparison rather than by a rule.
DECLARED: dict[str, tuple[str, ...]] = {
    "2": ("COMP-ASKED-001", "COMP-SHAPE-001", "COMP-SCHEMA-001"),
    "9": ("COMP-ASKED-001", "COMP-SHAPE-001", "COMP-SCHEMA-001"),
}


# ------------------------------------------------------------------- driving
# These are registry checks, so they are evaluated directly. ``spec_fixtures``
# drives the spec rulebook, whose ids are the DATA-001 family - a different
# registry, and passing a registry code to it reports "did not run" rather than
# failing, which is exactly the silence this file exists to break.
def _out(ctx, code):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _clean(ctx, code):
    """Ran, looked, and found nothing."""
    out = _out(ctx, code)
    assert out.status in (RuleStatus.PASSED, RuleStatus.PASS_WITH_TOLERANCE), (
        f"{code}: {out.status.value} - {out.skipped_reason or out.summary}"
    )
    return out


def _reports(ctx, code, expected=None):
    """Found something and said so, at whatever level the check carries."""
    out = _out(ctx, code)
    assert out.status in (RuleStatus.EXCEPTION, RuleStatus.WARNING), (
        f"{code} reported {out.status.value} when it should have reported something"
        f"{': ' + out.skipped_reason if out.skipped_reason else ''}"
    )
    if expected is not None:
        assert out.records_affected == expected, [e.reference for e in out.exceptions]
    return out


def _declined(ctx, code, *because):
    """Could not look, and said why in words naming the gap."""
    out = _out(ctx, code)
    assert out.status is RuleStatus.NOT_RUN, (
        f"{code} reported {out.status.value}; a check that cannot look must never pass"
    )
    assert out.skipped_reason, f"{code} declined without saying why"
    for word in because:
        assert word.lower() in out.skipped_reason.lower(), out.skipped_reason
    return out


def _reason(out) -> str:
    """Why the check says it reported, with the row's own values left out.

    The summary plus whatever the exception record offers as explanation. A
    comparison of raw records would differ on the invoice date alone, which is
    not the check distinguishing anything.
    """
    notes = [str((e.computed or {}).get("note", "")) for e in out.exceptions]
    return " ".join([out.summary, *notes]).lower()


def _said(out) -> str:
    """Everything the check put in front of an auditor, as one string."""
    parts = [out.summary]
    for record in out.exceptions:
        parts.append(record.reference or "")
        parts.extend(f"{k}={v}" for k, v in (record.computed or {}).items())
    return " ".join(parts).lower()


def _sales(rows, **kwargs):
    return case(sales=rows, **kwargs)


def _purchases(rows, **kwargs):
    return case(purchases=rows, **kwargs)


# --------------------------------------------------- the roster, in both directions
class TestEveryRowIsAnsweredBySomething:
    @pytest.mark.parametrize(("number", "codes"), sorted(ANSWERS.items()))
    def test_the_check_it_names_exists(self, number, codes):
        for code in codes:
            assert get_rule(code) is not None, f"rule {number} names {code}, which is not registered"

    @pytest.mark.parametrize(("number", "codes"), sorted(DECLARED.items()))
    def test_a_row_answered_by_a_module_reads_its_own_declaration(self, number, codes):
        """Not a sentence typed in here. The module that performs the check
        declares it, and this reads the declaration - so the roster cannot
        claim a check the code stopped performing."""
        declared = {check.code for check in completeness.DECLARES}
        for code in codes:
            assert code in declared, f"rule {number} names {code}, which nothing declares"

    def test_the_twelve_rows_are_the_twelve_this_file_claims(self):
        """Six and seven, fifteen and sixteen are elsewhere. Everything from 1
        to 14 is accounted for in one of the two files or this assertion
        fails - which is what stops a row being quietly dropped."""
        here = set(ANSWERS) | set(DECLARED)
        elsewhere = {"6", "7"}
        assert here | elsewhere == {str(n) for n in range(1, 15)}


# ------------------------------------------------------------------ 1 and 8
class TestRuleOne:
    """Total standard-rated sales in the analysis against the return's box."""

    def test_a_register_agreeing_with_the_box_passes(self):
        returned = vat_return(amounts={"total_sales": D("1000.00")})
        found = _clean(_sales([row()], returned=returned), "RC-SAL-001")
        assert found.records_evaluated or found.metrics

    def test_a_difference_is_reported(self):
        """The schedule's action: ask the taxpayer for clarification."""
        returned = vat_return(amounts={"total_sales": D("4000.00")})
        found = _reports(_sales([row()], returned=returned), "RC-SAL-001")
        assert "3,000" in found.summary or "3000" in found.summary.replace(",", "")

    def test_the_action_the_schedule_states_is_to_ask(self):
        assert "ask the taxpayer for clarification" in schedule_row("1").action.lower()

    def test_a_box_the_return_does_not_state_is_not_a_difference(self):
        """Working rule 2. A box left blank and a box stating nil are different
        claims, and only the file knows which this is - so the comparison says
        it could not look rather than reporting the register as the whole gap."""
        _declined(_sales([row()], returned=vat_return()), "RC-SAL-001", "not present")

    def test_no_return_at_all_is_the_same_answer(self):
        _declined(_sales([row()]), "RC-SAL-001")


class TestRuleEight:
    """The same comparison on the purchase side."""

    def test_a_register_agreeing_with_the_box_passes(self):
        returned = vat_return(amounts={"total_purchases": D("1000.00")})
        _clean(_purchases([row()], returned=returned), "RC-PUR-001")

    def test_a_difference_is_reported(self):
        returned = vat_return(amounts={"total_purchases": D("9000.00")})
        _reports(_purchases([row()], returned=returned), "RC-PUR-001")

    def test_the_action_the_schedule_states_is_to_ask(self):
        assert "ask the taxpayer for clarification" in schedule_row("8").action.lower()


# ----------------------------------------------------------------- 2 and 9
class TestRulesTwoAndNine:
    """Fields requested in the notice, against fields received in the report.

    Answered by the completeness comparison, which is why there is no rule to
    run. What is asserted is that the declaration says what the row asks, and
    that it says plainly whose fact it is: a schedule that came back narrower
    than it went out is a fact about the file, and reporting it as taxpayer
    non-compliance is what working rule 2b forbids.
    """

    def _declared(self, code: str):
        return next(check for check in completeness.DECLARES if check.code == code)

    def test_the_row_asks_about_the_fields_on_the_notice(self):
        for number in ("2", "9"):
            assert "fields requested" in schedule_row(number).rule.lower()
            assert "fields received" in schedule_row(number).rule.lower()

    def test_the_shape_check_compares_the_returned_workbook_with_the_one_sent(self):
        check = self._declared("COMP-SHAPE-001")
        assert "column headers" in check.what_is_checked
        assert "template that went out" in check.what_is_checked.replace("\n", " ")

    def test_and_the_schema_check_reaches_the_files_no_template_was_sent_for(self):
        """Most of what is asked for never had a blank template, so a check
        that only compared against one would answer the row for a minority of
        the pack and look like it had answered it for all of it."""
        check = self._declared("COMP-SCHEMA-001")
        assert "whether or not a template was ever sent" in check.what_is_checked

    def test_a_missing_field_is_a_fact_about_the_file(self):
        check = self._declared("COMP-SCHEMA-001")
        assert "property of the file" in check.means
        assert "rather than as a finding against the taxpayer" in check.means

    def test_the_action_is_to_ask_for_what_is_missing(self):
        for number in ("2", "9"):
            assert "provide them" in schedule_row(number).action.lower()

    def test_each_one_says_what_would_settle_it(self):
        """What the auditor asks for. A gap with nothing named beside it is a
        screen an auditor has to translate into a request themselves."""
        for code in ("COMP-ASKED-001", "COMP-SHAPE-001", "COMP-SCHEMA-001"):
            assert self._declared(code).settled_by, code


# ---------------------------------------------------------------- 3 and 10
class TestRulesThreeAndTen:
    """Completeness of data across all fields."""

    def _without(self, *fields: str):
        """A register whose upload could not bind these canonical fields."""
        view = register([row()], DatasetKind.SALES_REGISTER)
        view.missing_fields = list(fields)
        return context(**{DatasetKind.SALES_REGISTER: view})

    def test_a_register_carrying_every_required_column_passes(self):
        _clean(_sales([row()], returned=vat_return()), "SR-STR-001")

    def test_a_register_missing_its_required_columns_says_which(self):
        """Names them. "Required columns missing" sends an auditor back to the
        file to work out which, and the request they write has to name one."""
        found = _reports(self._without("counterparty_tax_id", "description"), "SR-STR-001")
        assert "counterparty_tax_id" in found.summary
        assert "description" in found.summary

    def test_a_line_with_no_invoice_number_is_reported(self):
        _reports(_sales([row(number=None)], returned=vat_return()), "SR-CMP-001")

    def test_a_line_with_no_date_is_reported(self):
        _reports(_sales([row(invoice_date=None)], returned=vat_return()), "SR-CMP-002")

    def test_a_line_with_no_customer_identifier_is_reported(self):
        _reports(_sales([row(counterparty_tax_id=None)], returned=vat_return()), "SR-CMP-003")

    def test_the_same_three_are_asked_of_the_purchase_register(self):
        _reports(_purchases([row(number=None)]), "PR-CMP-001")
        _reports(_purchases([row(invoice_date=None)]), "PR-CMP-002")
        _reports(_purchases([row(counterparty_tax_id=None)]), "PR-CMP-003")

    def test_a_complete_register_passes_having_looked(self):
        for code in ("SR-CMP-001", "SR-CMP-002", "SR-CMP-003"):
            _clean(_sales([row()], returned=vat_return()), code)


# ---------------------------------------------------------------- 4 and 11
class TestRulesFourAndEleven:
    """Calculate and verify the tax rate applied in the analysis."""

    def test_a_line_at_the_standard_rate_passes(self):
        _clean(_sales([row()], returned=vat_return()), "SR-RAT-001")

    def test_a_rate_outside_the_band_is_reported(self):
        """Nine per cent is not a rate a Saudi supply carries, and the rule
        says so by arithmetic rather than by reading a treatment column."""
        odd = row(vat_charged=D("90.00"), total_incl_vat=D("1090.00"), implied_vat_rate=D("0.09"))
        _reports(_sales([odd], returned=vat_return()), "SR-RAT-001")

    def test_arithmetic_that_does_not_add_up_is_its_own_report(self):
        """The rate can be right and the line still wrong. Two checks, because
        an auditor asks the taxpayer two different questions."""
        broken = row(total_incl_vat=D("9999.00"))
        _reports(_sales([broken], returned=vat_return()), "SR-ARI-001")

    def test_the_purchase_side_asks_both_the_same_way(self):
        _clean(_purchases([row()]), "PR-RAT-001")
        _reports(_purchases([row(total_incl_vat=D("9999.00"))]), "PR-ARI-001")

    def test_the_action_the_schedule_states_is_an_observation(self):
        """Not a request. The rate is computed from the file, so there is
        nothing to ask: the auditor records what the arithmetic shows."""
        for number in ("4", "11"):
            assert "observation" in schedule_row(number).action.lower()


# ---------------------------------------------------------------------- 5
class TestRuleFive:
    """Gaps in the sales invoice sequence."""

    def _series(self, numbers):
        return [row(number=f"INV-{n:04d}", row_number=n) for n in numbers]

    def test_an_unbroken_run_passes(self):
        _clean(_sales(self._series(range(1, 31)), returned=vat_return()), "SR-SEQ-001")

    def test_a_missing_number_in_the_middle_is_reported(self):
        """Twenty-nine of thirty present, and the one absent is named."""
        numbers = [n for n in range(1, 31) if n != 17]
        found = _reports(_sales(self._series(numbers), returned=vat_return()), "SR-SEQ-001")
        assert "inv-0017" in _said(found)

    def test_too_short_a_series_says_so_rather_than_passing(self):
        """Five references are not a sequence, and testing them as one would
        report a gap on any register that simply starts partway through."""
        _declined(_sales(self._series(range(1, 6)), returned=vat_return()), "SR-SEQ-001", "long enough")

    def test_the_action_the_schedule_states_is_to_ask(self):
        assert "ask the taxpayer for clarification" in schedule_row("5").action.lower()


# --------------------------------------------------------------------- 12
class TestRuleTwelve:
    """Duplicate input VAT deduction, by invoice number, value and supplier."""

    def test_one_invoice_from_one_supplier_passes(self):
        _clean(_purchases([row()]), "PR-DUP-001")

    def test_the_same_invoice_twice_from_one_supplier_is_reported(self):
        twice = [row(row_number=2), row(row_number=3)]
        _reports(_purchases(twice), "PR-DUP-001")

    def test_the_supplier_is_part_of_the_identity(self):
        """Two suppliers legitimately number their invoices the same way, and a
        check keyed on the number alone would report every one of them."""
        others = [
            row(row_number=2, counterparty_tax_id="300000000000003", counterparty_name="Acme"),
            row(row_number=3, counterparty_tax_id="399999999999993", counterparty_name="Beta"),
        ]
        _clean(_purchases(others), "PR-DUP-001")

    def test_one_invoice_covering_two_lines_is_one_invoice(self):
        """The grain of the file, read from the file. An invoice for two items
        is two rows under one number and is not a duplicate claim."""
        lines = [
            row(
                row_number=2,
                description="Desks",
                amount_excl_vat=D("600.00"),
                vat_charged=D("90.00"),
                total_incl_vat=D("690.00"),
            ),
            row(
                row_number=3,
                description="Chairs",
                amount_excl_vat=D("400.00"),
                vat_charged=D("60.00"),
                total_incl_vat=D("460.00"),
            ),
        ]
        found = _out(_purchases(lines), "PR-DUP-001")
        assert found.status is not RuleStatus.EXCEPTION, [e.reference for e in found.exceptions]

    def test_the_action_the_schedule_states_is_an_observation(self):
        assert "observation" in schedule_row("12").action.lower()


# ----------------------------------------------------------------- 13 and 14
class TestRulesThirteenAndFourteen:
    """Invoice dates outside the return period - two rows, and one check.

    The register here is otherwise the right quarter, with one line out of
    place. That is the case the schedule asks about: a wholly misfiled register
    is a different answer and has its own test at the end.
    """

    def _mixed(self, *stray: date):
        """A register of the period under audit, plus the strays named."""
        inside = [
            row(number=f"INV-{n:04d}", row_number=n, invoice_date=date(2025, 2, n)) for n in range(1, 6)
        ]
        out = [
            row(number=f"OUT-{n:04d}", row_number=20 + n, invoice_date=when)
            for n, when in enumerate(stray, start=1)
        ]
        return _purchases(inside + out)

    def test_a_register_wholly_inside_the_period_passes(self):
        _clean(self._mixed(), "PR-PER-001")

    def test_an_invoice_dated_after_the_period_is_reported(self):
        found = _reports(self._mixed(date(2025, 4, 10)), "PR-PER-001", expected=1)
        assert "outside" in found.summary.lower()

    def test_an_invoice_dated_before_the_period_is_reported(self):
        found = _reports(self._mixed(date(2024, 12, 20)), "PR-PER-001", expected=1)
        assert "outside" in found.summary.lower()

    def test_a_register_with_no_dates_says_so_rather_than_passing(self):
        _declined(_purchases([row(invoice_date=None)]), "PR-PER-001", "invoice date")

    def test_the_two_rows_state_different_reasons(self):
        """From the schedule itself, so the gap below is measured against the
        source rather than against anybody's memory of it."""
        assert "after the VAT return period" in schedule_row("13").rule
        assert "before the VAT return period" in schedule_row("14").rule
        assert "duplicate deduction" in schedule_row("14").action

    def test_a_register_of_the_wrong_quarter_is_a_different_answer_and_says_so(self):
        """Not rules 13 and 14, and good behaviour. Every dated line outside
        the period is one question - which quarter this file covers - and this
        one does say how the register sits against the period."""
        whole = _purchases(
            [row(invoice_date=date(2024, 11, 5)), row(row_number=3, invoice_date=date(2024, 12, 20))]
        )
        found = _reports(whole, "PR-PER-001")
        assert "which quarter the file covers" in found.summary
        assert found.amount_affected is None, "a misfiled register is not tax at risk"

    def test_the_finding_says_which_side_of_the_period_it_found(self):
        """Not "the dates differ" - of course they do. Whether the *reason* the
        check gives distinguishes a deduction taken before the tax point arose
        from one at risk of having been taken twice.

        An earlier draft of this test compared the whole output and passed on
        the differing date strings alone, which proved nothing: the auditor
        reads the reason, not the row.
        """
        before = _out(self._mixed(date(2024, 12, 20)), "PR-PER-001")
        after = _out(self._mixed(date(2025, 4, 10)), "PR-PER-001")
        assert _reason(before) != _reason(after), f"both read: {_reason(before)!r}"

    def test_a_later_invoice_names_the_tax_point(self):
        """Rule 13's reason: deducted before the entitlement arose."""
        found = _out(self._mixed(date(2025, 4, 10)), "PR-PER-001")
        assert "tax point" in _said(found)
        assert "duplicate" not in _said(found), "rule 14's reason on rule 13's finding"

    def test_an_earlier_invoice_names_the_duplicate_deduction_risk(self):
        """Rule 14's reason, in the schedule's own terms."""
        found = _out(self._mixed(date(2024, 12, 20)), "PR-PER-001")
        assert "duplicate" in _said(found)
        assert "tax point" not in _said(found), "rule 13's reason on rule 14's finding"

    def test_each_line_says_which_side_it_fell_on(self):
        """So a register holding both is two findings and not one. The
        consolidation layer groups on the shape of the sentence, which is what
        turns these into the two causes the schedule asks about."""
        found = _out(self._mixed(date(2024, 12, 20), date(2025, 4, 10)), "PR-PER-001")
        sides = {e.computed["falls"] for e in found.exceptions}
        assert len(sides) == 2, sides

    def test_the_summary_names_both_counts(self):
        """One count hides the other. A register with two later invoices and
        one earlier one is two questions, and the row says so before anybody
        opens it."""
        found = _out(self._mixed(date(2024, 12, 20), date(2025, 4, 10)), "PR-PER-001")
        assert "1 dated after" in found.summary
        assert "1 dated before" in found.summary

    def test_the_sales_register_is_split_the_same_way_without_borrowing_the_reason(self):
        """The split is structural and applies to both registers. The purchase
        reasons are the schedule's and are purchase-specific, so the sales side
        states what a sales register can support and no more - a consequence
        invented to match would be a rule the schedule does not state."""
        inside = [row(number=f"S-{n}", row_number=n, invoice_date=date(2025, 2, n)) for n in range(1, 4)]
        stray = row(number="S-99", row_number=21, invoice_date=date(2024, 12, 20))
        found = _out(_sales(inside + [stray], returned=vat_return()), "SR-PER-001")
        said = _said(found)
        assert "before the period under audit" in said
        assert "duplicate" not in said
        assert "tax point" not in said

    def test_every_side_and_direction_has_a_reason(self):
        """A rename of a register's name would otherwise fail on a case rather
        than on the build - which is how it would be found."""
        from app.rules.registers import _AFTER, _BEFORE, _SIDES, _WHY_IT_MATTERS

        for side in _SIDES:
            for direction in (_AFTER, _BEFORE):
                assert _WHY_IT_MATTERS.get((side, direction)), (side, direction)
