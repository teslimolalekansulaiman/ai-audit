"""Four checks the audit team's own rule list asked for.

Two are arithmetic over a register and two are the regulatory path, and the
division is the point: whether a stretch of days carries no invoice, and
whether a customer was billed at least as much as they were credited, are
questions with one right answer that a model has no business touching. Whether
a purchase falls outside the taxpayer's economic activity is not, and no
keyword list will ever settle it.

Their rule 6 - sales run continuously - and rule 7 - a negative has a matching
positive for the same customer - are here as SR-DAY-001 and SR-NEG-002.

Their rules 15 and 16 - Article 50 restricted purchases, and purchases that do
not fit the business - are the regulatory sweep, and two things stood between
it and an auditor: the question named the rule instead of the article and never
named the invoices, and the pass read the first six hundred rows of the file
rather than the six hundred most likely to engage the provision.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

import app.rules  # noqa: F401 - registers every rule
from app.ai.sweep import MAX_LINES, Line, choose
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, RuleStatus
from app.investigation.models import RegulatoryCandidate
from app.investigation.regulatory_signals import cite, to_signal
from app.rules.registry import RegisterView, RowView, RuleContext, get_rule


def _row(n, ref, when, who="Acme", amount="1000", vat="150", tax_id="300000000000003"):
    return RowView(
        n,
        n,
        ref,
        when,
        tax_id,
        who,
        "goods",
        Decimal(amount),
        Decimal(vat),
        Decimal(amount) + Decimal(vat),
        Decimal("0.15"),
    )


def _ctx(rows, missing=()):
    view = RegisterView(
        dataset_id=uuid.uuid4(),
        kind=DatasetKind.SALES_REGISTER,
        rows=rows,
        missing_fields=list(missing),
    )
    return RuleContext(
        datasets={DatasetKind.SALES_REGISTER: view},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2024, 1, 1),
        period_to=date(2024, 3, 31),
    )


def _run(code, rows, missing=()):
    return get_rule(code).evaluate(_ctx(rows, missing))


class TestSalesRunContinuously:
    """Rule 6. A break in trading, against what this file calls normal."""

    def _daily(self, days, start=date(2024, 1, 1)):
        return [_row(n, f"INV-{n:04d}", start + timedelta(days=n)) for n in range(days)]

    def test_an_unbroken_run_of_trading_days_passes(self):
        outcome = _run("SR-DAY-001", self._daily(60))
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["quiet_stretches"] == "0"

    def test_a_long_silence_in_a_daily_register_is_reported(self):
        rows = self._daily(20) + [
            _row(n, f"INV-9{n:03d}", date(2024, 2, 15) + timedelta(days=n)) for n in range(30)
        ]
        outcome = _run("SR-DAY-001", rows)
        assert outcome.status is RuleStatus.WARNING
        assert outcome.exceptions
        gap = outcome.exceptions[0]
        assert gap.computed["last_line_before"] == "2024-01-20"
        assert gap.computed["next_line_after"] == "2024-02-15"

    def test_a_monthly_biller_is_not_reported_for_billing_monthly(self):
        """The whole reason the threshold is relative and not a fixed number."""
        rows = [
            _row(n, f"INV-{n:04d}", date(2024, month, 5))
            for n, month in enumerate(list(range(1, 13)) * 2, start=1)
        ]
        outcome = _run("SR-DAY-001", rows)
        assert outcome.status is RuleStatus.PASSED
        assert int(outcome.metrics["typical_gap_days"]) > 20

    def test_too_few_dated_lines_to_know_what_normal_is(self):
        outcome = _run("SR-DAY-001", self._daily(6))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "too few" in outcome.summary

    def test_b2c_is_read_from_the_file_and_never_assumed(self):
        """No sector list decides this. The register says who it sold to."""
        consumers = [
            _row(n, f"INV-{n:04d}", date(2024, 1, 1) + timedelta(days=n), tax_id="") for n in range(30)
        ]
        outcome = _run("SR-DAY-001", consumers)
        assert outcome.metrics["lines_naming_no_tax_identifier"] == "30"

    def test_a_register_with_no_identifier_column_says_so_rather_than_guessing(self):
        outcome = _run("SR-DAY-001", self._daily(30), missing=("customer_vatin",))
        assert outcome.metrics["counterparty_tax_identifier"] == "not a column of this register"
        assert "lines_naming_no_tax_identifier" not in outcome.metrics


class TestANegativeNeedsAPositive:
    """Rule 7. A credit reduces a supply, so the supply should be here."""

    def test_a_credit_covered_by_a_larger_sale_to_the_same_customer_passes(self):
        rows = [
            _row(1, "INV-1", date(2024, 1, 5), "Acme", "1000", "150"),
            _row(2, "CN-1", date(2024, 1, 9), "Acme", "-300", "-45"),
        ]
        assert _run("SR-NEG-002", rows).status is RuleStatus.PASSED

    def test_credited_more_than_billed_is_reported_with_the_uncovered_part(self):
        rows = [
            _row(1, "INV-1", date(2024, 1, 5), "Acme", "200", "30"),
            _row(2, "CN-1", date(2024, 1, 9), "Acme", "-900", "-135"),
        ]
        outcome = _run("SR-NEG-002", rows)
        assert outcome.status is RuleStatus.WARNING
        assert outcome.exceptions[0].computed["not_offset"] == "700.00"

    def test_a_credit_to_a_customer_never_billed_is_reported(self):
        rows = [
            _row(1, "INV-1", date(2024, 1, 5), "Acme", "1000", "150"),
            _row(2, "CN-9", date(2024, 1, 9), "Ghost Co", "-400", "-60"),
        ]
        outcome = _run("SR-NEG-002", rows)
        assert outcome.status is RuleStatus.WARNING
        assert outcome.exceptions[0].computed["billed"] == "0.00"

    def test_the_question_is_per_customer_and_not_across_the_register(self):
        """Beta's sales must not cover Acme's credit note."""
        rows = [
            _row(1, "INV-1", date(2024, 1, 5), "Acme", "100", "15"),
            _row(2, "CN-1", date(2024, 1, 9), "Acme", "-900", "-135"),
            _row(3, "INV-2", date(2024, 1, 9), "Beta", "50000", "7500"),
        ]
        assert _run("SR-NEG-002", rows).status is RuleStatus.WARNING

    def test_negatives_naming_nobody_are_not_a_pass(self):
        """A register with no counterparty cannot answer, so it says so."""
        rows = [
            _row(1, "INV-1", date(2024, 1, 5), "Acme", "1000", "150"),
            _row(2, "CN-2", date(2024, 1, 9), "", "-100", "-15"),
        ]
        outcome = _run("SR-NEG-002", rows)
        assert outcome.status is RuleStatus.NOT_RUN

    def test_a_register_with_no_negatives_passes_having_looked(self):
        outcome = _run("SR-NEG-002", [_row(1, "INV-1", date(2024, 1, 5))])
        assert outcome.status is RuleStatus.PASSED


def _candidate(**kw):
    defaults = dict(
        document_code="VAT-IR",
        article_number="50",
        citation_id="vat-ir:50:1",
        rule="Input tax on catering and entertainment is not deductible",
        obligation="Goods and services received outside economic activity",
        criteria="the description names hospitality, catering or entertainment",
        dataset="PURCHASE_REGISTER",
        engaged_rows=[{"ref": f"PINV-{n:04d}"} for n in (12, 48, 103)],
        unclear_rows=[],
        lines_examined=600,
        population=2400,
        amount=Decimal("184300.00"),
        vat_at_risk=Decimal("27645.00"),
        disqualifying_facts=[],
        what_would_settle_it="",
    )
    defaults.update(kw)
    return RegulatoryCandidate(**defaults)


class TestTheQuestionReadsAsAnAuditorWouldAskIt:
    """Rules 15 and 16, as they reach the investigation screen."""

    def test_it_opens_with_the_provision(self):
        statement = to_signal(_candidate()).statement
        assert statement.startswith("Under VAT-IR Article 50")

    def test_it_names_the_lines_the_provision_reaches(self):
        statement = to_signal(_candidate()).statement
        assert "PINV-0012" in statement and "PINV-0103" in statement

    def test_a_long_list_is_counted_rather_than_recited(self):
        candidate = _candidate(engaged_rows=[{"ref": f"PINV-{n:04d}"} for n in range(40)])
        signal = to_signal(candidate)
        assert "and 34 more" in signal.statement
        assert signal.detail["lines"].count("PINV-") == 40

    def test_the_references_reach_the_detail_for_the_auditor(self):
        assert to_signal(_candidate()).detail["lines"] == "PINV-0012, PINV-0048, PINV-0103"

    def test_no_article_number_is_invented_when_the_sweep_recorded_none(self):
        """CLAUDE.md rule 3. A plausible citation is worse than none."""
        assert cite(_candidate(article_number=None)) == "VAT-IR"
        assert "Article" not in to_signal(_candidate(article_number=None)).statement

    def test_what_could_not_be_decided_is_said_in_the_sentence(self):
        candidate = _candidate(unclear_rows=[{"ref": "PINV-0500"}, {"ref": "PINV-0501"}])
        assert "2 line(s) could not be decided" in to_signal(candidate).statement

    def test_an_article_that_engaged_nothing_is_not_a_question(self):
        assert to_signal(_candidate(engaged_rows=[])) is None


def _line(n, description, who="Supplier"):
    return Line(row_id=uuid.uuid4(), ref=f"PINV-{n:04d}", counterparty=who, description=description)


class TestWhichLinesTheProvisionReads:
    """Rules 15 and 16, and the ceiling that decided whether they found anything."""

    CRITERIA = "the description names hospitality, catering or entertainment"
    RULE = "Input tax on catering and entertainment is not deductible"

    def _register(self, size=4900):
        rows = [_line(n, "monthly consumables and office stationery") for n in range(1, size)]
        rows += [
            _line(size + 1, "catering services for the annual staff party"),
            _line(size + 30, "restaurant hospitality for visiting clients"),
            _line(size + 55, "entertainment expenses, corporate box hire"),
        ]
        return rows

    def test_a_register_inside_the_budget_is_read_whole(self):
        rows = self._register(size=100)
        picked, _ = choose(rows, self.CRITERIA, self.RULE)
        assert len(picked) == len(rows)

    def test_the_engaging_lines_are_found_wherever_they_sit_in_the_file(self):
        """The defect this replaces: they were at row 4900 and never read."""
        rows = self._register()
        picked, matched = choose(rows, self.CRITERIA, self.RULE)
        found = {line.ref for line in picked}
        assert matched == 3
        for line in rows[-3:]:
            assert line.ref in found
        first_page = {line.ref for line in rows[:MAX_LINES]}
        assert not any(line.ref in first_page for line in rows[-3:])

    def test_the_budget_is_not_spent_only_on_what_the_words_matched(self):
        """Otherwise the pass only ever confirms what a word list already knew."""
        rows = self._register()
        picked, matched = choose(rows, self.CRITERIA, self.RULE)
        assert len(picked) == MAX_LINES
        assert len(picked) - matched > MAX_LINES // 2

    def test_the_unmatched_share_is_spread_across_the_file(self):
        rows = self._register()
        picked, _ = choose(rows, self.CRITERIA, self.RULE)
        positions = [int(line.ref.removeprefix("PINV-")) for line in picked]
        assert max(positions) - min(positions) > len(rows) // 2

    def test_reading_the_same_file_twice_reads_the_same_lines(self):
        rows = self._register()
        first, _ = choose(rows, self.CRITERIA, self.RULE)
        second, _ = choose(rows, self.CRITERIA, self.RULE)
        assert [line.ref for line in first] == [line.ref for line in second]

    def test_lines_come_back_in_file_order(self):
        rows = self._register()
        picked, _ = choose(rows, self.CRITERIA, self.RULE)
        order = {line.ref: n for n, line in enumerate(rows)}
        assert [order[line.ref] for line in picked] == sorted(order[line.ref] for line in picked)

    def test_criteria_with_no_content_words_still_reads_across_the_whole_file(self):
        rows = self._register()
        picked, matched = choose(rows, "of the and to", "")
        assert matched == 0
        positions = [int(line.ref.removeprefix("PINV-")) for line in picked]
        assert max(positions) > len(rows) - 200

    @pytest.mark.parametrize("criteria", ["الضيافة والولائم", "hospitality"])
    def test_the_criteria_are_matched_in_the_language_the_file_is_written_in(self, criteria):
        rows = [_line(n, "أدوات مكتبية") for n in range(1, 900)]
        rows.append(_line(901, "خدمات الضيافه للعملاء"))
        rows.append(_line(902, "hospitality for clients"))
        picked, _ = choose(rows, criteria, "")
        assert {"PINV-0901", "PINV-0902"} & {line.ref for line in picked}
