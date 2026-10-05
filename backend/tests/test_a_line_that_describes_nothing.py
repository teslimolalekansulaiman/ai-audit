"""A register whose description column is empty, and nothing that said so.

The description is the only field on a transaction-level document that says
what a transaction *was*. Every other column says when, how much or with whom,
and none of those can be read for meaning. So the lines that carry no
description are exactly the lines no semantic check can reach: rule 15 cannot
ask whether a purchase engages Article 50, rule 22 cannot ask what a deposit
was for, and the treatment and duplicate checks lose the field that would tell
two similar lines apart.

That was measurable and nothing measured it. The sales and purchase registers
had no description check at all. The bank statement had one, but it tested a
date, an amount and a description together under the name "states when, how
much and what it was" - so a line missing only its narrative was reported by a
verdict that never said which of the three was absent, and no request could be
drafted for the one that was.

This pins the check that fills the gap, and four things about it that are
easier to get wrong than they look.

**An absent column is a finding, not a decline.** The column is what the rule is
about. A document without one has failed the check rather than escaped it, and
reporting NOT_RUN would file the loudest version of this fact under "we did not
look".

**What says nothing is a shape, never a vocabulary.** Empty, whitespace, and a
value carrying no letter in any script. The word list beside those is a fast
path and declares itself one, because a list of English placeholders is exactly
the bias rule 1 exists to prevent.

**A pass says what it did not test.** A description reading "goods" is present
and says nothing, and a rule that claimed the descriptions were *good* would be
claiming to have read what it only counted.

**One cause stays one finding.** The bank's completeness check gave up the
description when this took it, so a blank narrative is reported once.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules import descriptions
from app.rules.registry import all_rules, get_rule

from .spec_fixtures import bank, bank_line, case, row

# The two registers and the statement the check is installed against.
CODES = ("SR-DSC-001", "PR-DSC-001", "BNK-DSC-001")


def described(n: int = 3, *, text: str = "Office supplies"):
    return [row(f"INV-{i:04d}", row_id=f"r{i}", description=text) for i in range(1, n + 1)]


def outcome_for(ctx, code: str):
    """One registry rule against one context.

    Through the rule's own callable rather than the spec engine: these live in
    the registry that the validation screen draws from, and `engine.run` only
    knows the rules the spec declares.
    """
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def sales(rows, **kw):
    return case(sales=rows, **kw)


def purchases(rows, **kw):
    return case(purchases=rows, **kw)


class TestWhatCountsAsSayingNothing:
    """Structural first, and a word list second that says it is second."""

    @pytest.mark.parametrize("value", ["", "   ", "\t\n", None])
    def test_an_empty_value_says_nothing(self, value):
        assert descriptions.states_nothing(value) is True

    @pytest.mark.parametrize("value", ["-", "--", ".", "...", "0", "###", "/", "( )", "0.00"])
    def test_a_value_with_no_letter_in_it_says_nothing(self, value):
        """The structural test that replaces a list of punctuation marks. It
        holds for every script at once, which a list never does."""
        assert descriptions.states_nothing(value) is True

    @pytest.mark.parametrize("value", ["N/A", "n/a", "None", "NIL", "Unknown", "not stated"])
    def test_the_placeholder_list_catches_the_words_a_shape_cannot(self, value):
        assert descriptions.states_nothing(value) is True

    @pytest.mark.parametrize("value", ["لا يوجد", "غير محدد"])
    def test_the_list_is_not_only_english(self, value):
        """Rule 1. A placeholder list that knew only English would read an
        Arabic register as fully described and pass it."""
        assert descriptions.states_nothing(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            "Office supplies",
            "قيمة عربة الايسكريم و بانكيك في احتفال العيد",
            "NA-4471 spare part",
            "N/A pending supplier invoice",
            "Nilesat subscription",
        ],
    )
    def test_a_real_description_is_not_caught_by_any_of_them(self, value):
        """The last three are the reason the list is compared whole rather than
        searched for inside a longer string. A rule that flagged "Nilesat" as
        "nil" would be a rule that reports a description as absent when the file
        states one, which is worse than missing the blank ones."""
        assert descriptions.states_nothing(value) is False

    def test_the_list_is_a_fast_path_and_not_the_definition(self):
        """Two of the three tests are structural, so a placeholder nobody has
        listed is still caught whenever it carries no letter. The list only has
        to reach the ones that do."""
        assert descriptions.states_nothing("-") is True
        assert descriptions.states_nothing("~~") is True


@pytest.mark.parametrize("code", CODES)
class TestEveryDocumentGetsTheSameCheck:
    """Rule 1, structurally. One implementation instantiated per document, so
    there is no file the check could have been tuned to."""

    def test_it_is_registered(self, code):
        assert get_rule(code) is not None, f"{code} is not in the catalogue"

    def test_it_declares_what_it_checks(self, code):
        spec = get_rule(code).spec
        assert spec.what_is_checked.strip()
        assert "description" in spec.what_is_checked.lower()

    def test_it_names_no_taxpayer_a_sector_or_a_language(self, code):
        spec = get_rule(code).spec
        text = f"{spec.name} {spec.what_is_checked}".lower()
        for word in ("school", "arabic", "english", "restaurant", "kindergarten"):
            assert word not in text, f"{code} names {word!r}"

    def test_no_document_is_proposed_for_it(self, code):
        """A hint is what makes the engine recommend asking for a *document*,
        and no document supplies a column the taxpayer left out of an export
        they wrote themselves. What is wanted is the register again with the
        field filled, which is a question - so the recommendation falls through
        to "ask for information"."""
        assert not get_rule(code).spec.evidence_hints


class TestTheFourAnswers:
    def test_a_register_with_no_description_column_is_a_finding(self):
        """Not a decline. The column is what this rule is about, so a file
        without one has failed the check rather than escaped it - and reporting
        NOT_RUN would file the loudest version of this under "we did not look"."""
        ctx = sales(described(3))
        ctx.datasets[DatasetKind.SALES_REGISTER].missing_fields = ["description"]
        got = outcome_for(ctx, "SR-DSC-001")

        assert got.status is RuleStatus.EXCEPTION
        assert "no description column" in got.summary.lower()
        assert got.metrics["column"] == "absent"

    def test_a_column_that_is_there_and_empty_is_a_finding_too(self):
        """And a different sentence. A column exported empty and one never sent
        are the same to every check that reads it, but not to the auditor
        writing to ask for it."""
        got = outcome_for(sales(described(4, text="")), "SR-DSC-001")

        assert got.status is RuleStatus.EXCEPTION
        assert "states nothing on any" in got.summary
        assert got.metrics["saying_nothing"] == "4"
        assert got.metrics["stated_not_assessed"] == "0"

    def test_some_lines_missing_is_a_warning_that_names_the_rows(self):
        """The auditor's "partial". The engine has no such status, so what
        carries the meaning is the count, the value and - the part that matters
        - the rows themselves, so a request can ask about those rather than
        about the register."""
        rows = [
            row("INV-0001", row_id="r1", description="Consulting fees"),
            row("INV-0002", row_id="r2", description=""),
            row("INV-0003", row_id="r3", description="   "),
            row("INV-0004", row_id="r4", description="Stationery"),
        ]
        got = outcome_for(sales(rows), "SR-DSC-001")

        assert got.status is RuleStatus.WARNING
        assert got.metrics["saying_nothing"] == "2"
        assert got.metrics["stated_not_assessed"] == "2"
        assert {e.reference for e in got.exceptions} == {"INV-0002", "INV-0003"}
        assert {e.row_id for e in got.exceptions} == {"r2", "r3"}

    def test_every_line_described_passes(self):
        got = outcome_for(sales(described(5)), "SR-DSC-001")

        assert got.status is RuleStatus.PASSED
        assert got.metrics["saying_nothing"] == "0"
        assert not got.exceptions

    def test_a_register_nobody_attached_declines_and_says_so(self):
        """Rule 2, the other half. Nothing was looked at, so nothing passed."""
        got = outcome_for(case(), "SR-DSC-001")

        assert got.status is RuleStatus.NOT_RUN
        assert got.skipped_reason


class TestWhatAPassMayClaim:
    def test_a_pass_says_it_did_not_read_what_it_counted(self):
        """A description reading "goods" is present and says nothing. A pass
        that did not carry this would be read as "the descriptions are good",
        which this has not tested and cannot."""
        got = outcome_for(sales(described(3, text="Goods")), "SR-DSC-001")

        assert got.status is RuleStatus.PASSED
        assert "not assessed here" in got.summary

    def test_so_does_a_partial_one(self):
        rows = [
            row("INV-0001", row_id="r1", description="Goods"),
            row("INV-0002", row_id="r2", description="-"),
        ]
        got = outcome_for(sales(rows), "SR-DSC-001")

        assert got.status is RuleStatus.WARNING
        assert "not assessed here" in got.summary

    def test_the_count_it_passed_without_assessing_is_a_number_on_the_verdict(self):
        """Rule 1's other half: a closed vocabulary has to declare how much of
        the population it could not speak to. Here that is every line it
        accepted, and it is reported rather than implied."""
        rows = [
            *[row(f"INV-{i}", row_id=f"r{i}", description="Consulting") for i in (1, 2, 3)],
            row("INV-4", row_id="r4", description=""),
        ]
        got = outcome_for(sales(rows), "SR-DSC-001")
        assert got.metrics["stated_not_assessed"] == "3"


class TestItMeasuresValueAndNotOnlyRows:
    def test_the_finding_carries_what_the_silent_lines_are_worth(self):
        """Twelve undescribed rows out of nine hundred is a different fact
        depending on whether they carry SAR 400 or a third of the register."""
        rows = [
            row("INV-0001", row_id="r1", description="Consulting", amount_excl_vat=Decimal("100.00")),
            row("INV-0002", row_id="r2", description="", amount_excl_vat=Decimal("9000.00")),
        ]
        got = outcome_for(sales(rows), "SR-DSC-001")

        assert got.amount_affected == Decimal("9000.00")
        assert got.metrics["value_undescribed"] == "9000.00"


class TestThePurchaseRegisterAndTheStatement:
    def test_the_purchase_register_answers_the_same_way(self):
        rows = [
            row("PI-0001", row_id="p1", description="سداد فاتورة لشهر مارس"),
            row("PI-0002", row_id="p2", description="N/A"),
        ]
        got = outcome_for(purchases(rows), "PR-DSC-001")

        assert got.status is RuleStatus.WARNING
        assert [e.reference for e in got.exceptions] == ["PI-0002"]

    def test_the_bank_statement_answers_the_same_way(self):
        got = outcome_for(
            case(
                statement=bank(
                    [
                        bank_line(
                            row_number=2,
                            row_id="b1",
                            description="تحويل داخلي",
                            deposit_amount=Decimal("500.00"),
                            transaction_date=date(2025, 5, 1),
                        ),
                        bank_line(
                            row_number=3,
                            row_id="b2",
                            description="",
                            deposit_amount=Decimal("700.00"),
                            transaction_date=date(2025, 5, 2),
                        ),
                    ]
                )
            ),
            "BNK-DSC-001",
        )

        assert got.status is RuleStatus.WARNING
        assert got.metrics["saying_nothing"] == "1"
        assert got.amount_affected == Decimal("700.00")


class TestOneCauseStaysOneFinding:
    """Rule 4. The bank's completeness check used to test the description too,
    so a blank narrative produced two findings of one cause under two names."""

    def test_the_completeness_check_no_longer_reads_the_description(self):
        lines = [
            bank_line(description="", deposit_amount=Decimal("500.00"), transaction_date=date(2025, 5, 1)),
        ]
        got = outcome_for(case(statement=bank(lines)), "BNK-CMP-001")

        assert got.status is RuleStatus.PASSED, got.summary
        assert "description" not in got.summary.lower()

    def test_and_still_reports_a_line_missing_its_date_or_amount(self):
        lines = [
            bank_line(
                description="Transfer",
                deposit_amount=None,
                withdrawal_amount=None,
                transaction_date=date(2025, 5, 1),
            ),
        ]
        got = outcome_for(case(statement=bank(lines)), "BNK-CMP-001")

        assert got.status is RuleStatus.WARNING
        assert "amount" in got.summary

    def test_the_two_checks_do_not_both_claim_the_description(self):
        """Read off the catalogue rather than a run, so it holds for a file
        nobody has built a fixture of."""
        completeness = get_rule("BNK-CMP-001").spec
        assert "what it was" not in completeness.name.lower()


class TestNothingElseWasDisturbed:
    def test_customs_keeps_its_own_description_check(self):
        """IMP-DSC-001 and EXP-DSC-001 accept a commodity code in place of
        words, which is right at a border and wrong everywhere else. Folding
        them into the generic check would have lost it, so they are left alone
        - and this fails if somebody later decides to tidy them in."""
        for code in ("IMP-DSC-001", "EXP-DSC-001"):
            spec = get_rule(code).spec
            assert "commodity code" in spec.what_is_checked.lower(), code

    def test_every_rule_code_is_still_unique(self):
        codes = [r.spec.code for r in all_rules()]
        assert len(codes) == len(set(codes))

    def test_the_check_reaches_the_documents_it_claims_to(self):
        wanted = {
            "SR-DSC-001": DatasetKind.SALES_REGISTER,
            "PR-DSC-001": DatasetKind.PURCHASE_REGISTER,
            "BNK-DSC-001": DatasetKind.BANK_STATEMENT,
        }
        for code, kind in wanted.items():
            assert get_rule(code).spec.requires == frozenset({kind}), code
