"""The probe engine.

A probe is the only thing a model will ever be allowed to author, so what it
can express and what it can reach are the properties worth pinning down. The
rest is the split the platform rests on: the probe says what to look at, and
the engine says what the answer is.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind
from app.probes import catalogue, execute
from app.probes.spec import (
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeOrigin,
    ProbeShape,
    ProbeStatus,
    SpecError,
    Threshold,
    ThresholdOp,
)
from app.rules.registry import MaterialityPolicy, RegisterView, RowView, RuleContext, TolerancePolicy


def _row(number: int, amount: str, vat: str, *, party: str | None = "300000000000003", day: int = 1):
    return RowView(
        row_id=number,
        row_number=number,
        invoice_number=f"SI-{number:05d}",
        invoice_date=date(2025, 1, day),
        counterparty_tax_id=party,
        counterparty_name="Someone" if party else None,
        description="Goods",
        amount_excl_vat=Decimal(amount),
        vat_charged=Decimal(vat),
        total_incl_vat=Decimal(amount) + Decimal(vat),
        implied_vat_rate=None,
    )


def _ctx(rows, kind=DatasetKind.SALES_REGISTER):
    return RuleContext(
        datasets={kind: RegisterView(dataset_id="d", kind=kind, rows=rows)},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )


class TestSpec:
    """What a probe can be. Everything outside this is refused, not ignored."""

    def test_a_spec_round_trips_through_json(self):
        """A round re-executes what it stored, so the store has to be lossless."""
        for probe in catalogue():
            assert Probe.from_json(probe.to_json()) == probe, probe.key

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(SpecError):
            Probe.from_json(
                {
                    "key": "x",
                    "dataset": "SALES_REGISTER",
                    "shape": "COUNT",
                    "where": [{"field": "bank_balance", "op": "gt", "value": "1"}],
                }
            )

    def test_an_unknown_dataset_is_refused(self):
        with pytest.raises(SpecError):
            Probe.from_json({"key": "x", "dataset": "PAYROLL", "shape": "COUNT"})

    def test_a_shape_that_sums_needs_something_summable(self):
        with pytest.raises(SpecError):
            Probe(
                key="x",
                title="t",
                question="q",
                dataset=DatasetKind.SALES_REGISTER,
                shape=ProbeShape.SUM,
                measure=ProbeField.COUNTERPARTY_NAME,
            )

    def test_a_concentration_needs_something_to_group_by(self):
        with pytest.raises(SpecError):
            Probe(
                key="x",
                title="t",
                question="q",
                dataset=DatasetKind.SALES_REGISTER,
                shape=ProbeShape.CONCENTRATION,
                measure=ProbeField.AMOUNT_EXCL_VAT,
            )

    def test_a_key_must_be_a_plain_identifier(self):
        """Keys name a record and appear in a URL; they are not free text."""
        with pytest.raises(SpecError):
            Probe(
                key="drop table; --",
                title="t",
                question="q",
                dataset=DatasetKind.SALES_REGISTER,
                shape=ProbeShape.COUNT,
            )

    def test_every_spec_reads_back_as_a_sentence(self):
        """An auditor has to be able to check the question by eye."""
        for probe in catalogue():
            sentence = probe.describe()
            assert len(sentence) > 20, probe.key
            assert probe.dataset.value.replace("_", " ").lower() in sentence.lower()


class TestEngine:
    """The half that computes the answer."""

    def test_count_measures_matching_rows(self):
        probe = Probe(
            key="big",
            title="Large invoices",
            question="How many invoices are over 500?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.COUNT,
            where=(Condition(ProbeField.AMOUNT_EXCL_VAT, CompareOp.GT, Decimal("500")),),
        )
        result = execute(probe, _ctx([_row(1, "1000", "150"), _row(2, "100", "15")]))
        assert result.measured == Decimal(1)
        assert result.rows_matched == 1
        assert result.rows_evaluated == 2

    def test_sum_totals_the_measure(self):
        probe = Probe(
            key="total",
            title="Total",
            question="What do these come to?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.SUM,
            measure=ProbeField.AMOUNT_EXCL_VAT,
        )
        result = execute(probe, _ctx([_row(1, "1000.10", "150"), _row(2, "100.05", "15")]))
        assert result.measured == Decimal("1100.15"), "money must stay exact"

    def test_share_is_of_the_whole_register(self):
        probe = Probe(
            key="share",
            title="Zero-rated share",
            question="How much of the register carries no VAT?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.SHARE,
            where=(Condition(ProbeField.VAT_CHARGED, CompareOp.EQ, Decimal("0")),),
            measure=ProbeField.AMOUNT_EXCL_VAT,
        )
        result = execute(probe, _ctx([_row(1, "250", "0"), _row(2, "750", "112.50")]))
        assert result.measured == Decimal("0.2500")

    def test_concentration_is_the_largest_group_of_what_matched(self):
        rows = [
            _row(1, "600", "0", party="A"),
            _row(2, "200", "0", party="B"),
            _row(3, "200", "0", party="C"),
        ]
        probe = Probe(
            key="conc",
            title="Concentration",
            question="Who takes the most?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.CONCENTRATION,
            measure=ProbeField.AMOUNT_EXCL_VAT,
            group_by=ProbeField.COUNTERPARTY_TAX_ID,
            threshold=Threshold(ThresholdOp.GT, Decimal("0.5")),
        )
        result = execute(probe, _ctx(rows))
        assert result.measured == Decimal("0.6000")
        assert result.status is ProbeStatus.FLAGGED
        assert result.detail[0].reference == "A"
        assert result.metrics["largest_group"] == "A"

    def _concentration(self, rows, threshold="0.25"):
        probe = Probe(
            key="conc",
            title="Concentration",
            question="Who moved the most?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.CONCENTRATION,
            measure=ProbeField.AMOUNT_EXCL_VAT,
            group_by=ProbeField.COUNTERPARTY_TAX_ID,
            threshold=Threshold(ThresholdOp.GT, Decimal(threshold)),
        )
        return execute(probe, _ctx(rows))

    def test_it_ranks_by_size_on_an_all_negative_population(self):
        """The fifth concentration in the codebase, and the last to learn it.

        Ranked by signed total, the least negative group is the largest - which
        on a register written entirely on the credit side names the smallest
        contributor. The rule layer was fixed for exactly this; the probe engine
        runs on every case, every round, and was not.
        """
        rows = [
            _row(1, "-52.17", "0", party="AT"),
            _row(2, "-151680.00", "0", party="R"),
            _row(3, "-9000.00", "0", party="M"),
        ]
        result = self._concentration(rows)
        assert result.metrics["largest_group"] == "R"
        assert result.detail[0].reference == "R"

    def test_the_share_is_of_size_so_a_threshold_can_be_exceeded(self):
        """A share computed against a netted denominator comes out below zero or
        above one, and a share below zero can never exceed a threshold - so a
        genuinely concentrated file read as within it. A silent pass."""
        rows = [
            _row(1, "-52.17", "0", party="AT"),
            _row(2, "-151680.00", "0", party="R"),
            _row(3, "-9000.00", "0", party="M"),
        ]
        result = self._concentration(rows)
        assert result.measured > Decimal("0.9")
        assert result.status is ProbeStatus.FLAGGED

    def test_the_denominator_is_reported_beside_the_share(self):
        """A share whose denominator is not on screen cannot be checked, and it
        is deliberately not the netted total that sits next to it."""
        rows = [_row(1, "-100.00", "0", party="A"), _row(2, "300.00", "0", party="B")]
        result = self._concentration(rows)
        assert result.metrics["share_of"] == "400.00"
        assert result.metrics["matched_value"] == "200.00"

    def test_a_file_where_the_sign_could_have_changed_the_answer_says_so(self):
        rows = [_row(1, "-100.00", "0", party="A"), _row(2, "-300.00", "0", party="B")]
        assert "negative" in self._concentration(rows).metrics["sign"]

    def test_an_ordinary_file_carries_no_caveat(self):
        """A caveat repeated on every file is one nobody reads."""
        rows = [_row(1, "100.00", "0", party="A"), _row(2, "300.00", "0", party="B")]
        assert "sign" not in self._concentration(rows).metrics

    def test_the_same_file_written_the_other_way_up_names_the_same_group(self):
        """The invariant the rule-layer fix turns on, asserted here too."""
        positive = [_row(1, "52.17", "0", party="AT"), _row(2, "151680.00", "0", party="R")]
        negative = [_row(1, "-52.17", "0", party="AT"), _row(2, "-151680.00", "0", party="R")]
        up = self._concentration(positive)
        down = self._concentration(negative)
        assert up.metrics["largest_group"] == down.metrics["largest_group"] == "R"
        assert up.measured == down.measured

    def test_distinct_counts_the_groups(self):
        probe = Probe(
            key="parties",
            title="Counterparties",
            question="How many distinct customers?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.DISTINCT,
            group_by=ProbeField.COUNTERPARTY_TAX_ID,
        )
        rows = [_row(1, "1", "0", party="A"), _row(2, "1", "0", party="A"), _row(3, "1", "0", party="B")]
        assert execute(probe, _ctx(rows)).measured == Decimal(2)

    def test_a_missing_dataset_is_not_run_rather_than_clean(self):
        """The same treatment a rule gets, for the same reason."""
        probe = Probe(
            key="purchases",
            title="Purchases",
            question="Anything here?",
            dataset=DatasetKind.PURCHASE_REGISTER,
            shape=ProbeShape.COUNT,
        )
        result = execute(probe, _ctx([_row(1, "100", "15")]))
        assert result.status is ProbeStatus.NOT_RUN
        assert "Purchase Register" in result.skipped_reason

    def test_an_absent_value_is_matched_by_is_null_and_nothing_else(self):
        rows = [_row(1, "100", "15", party=None), _row(2, "100", "15", party="A")]
        absent = Probe(
            key="absent",
            title="No tax ID",
            question="Which lines name no customer?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.COUNT,
            where=(Condition(ProbeField.COUNTERPARTY_TAX_ID, CompareOp.IS_NULL),),
        )
        assert execute(absent, _ctx(rows)).measured == Decimal(1)

        # A comparison against a value never silently matches a missing one.
        compared = Probe(
            key="compared",
            title="Not A",
            question="Which lines are not customer A?",
            dataset=DatasetKind.SALES_REGISTER,
            shape=ProbeShape.COUNT,
            where=(Condition(ProbeField.COUNTERPARTY_TAX_ID, CompareOp.NE, "A"),),
        )
        assert execute(compared, _ctx(rows)).measured == Decimal(0)

    def test_the_same_spec_gives_the_same_answer_every_time(self):
        """The property the whole design exists for."""
        rows = [_row(index, str(index * 37), "0", party=f"P{index % 5}") for index in range(1, 60)]
        probe = catalogue()[0]
        first = execute(probe, _ctx(rows))
        # Re-read from JSON, exactly as a later round would.
        again = execute(Probe.from_json(probe.to_json()), _ctx(rows))
        assert first.measured == again.measured
        assert first.summary == again.summary
        assert [row.reference for row in first.detail] == [row.reference for row in again.detail]

    def test_a_probe_reports_a_measure_and_never_a_vat_impact(self):
        """A probe is a lead. Pricing one would assert a finding."""
        for probe in catalogue():
            result = execute(probe, _ctx([_row(1, "100", "0")]))
            assert not hasattr(result, "vat_impact")
            assert result.summary


class TestCatalogue:
    def test_every_shipped_probe_says_who_asked_and_why(self):
        for probe in catalogue():
            assert probe.origin is ProbeOrigin.CATALOGUE, probe.key
            assert probe.question, probe.key
            assert probe.rationale, f"{probe.key} gives no reason for asking"

    def test_a_flagged_probe_names_what_would_settle_it(self):
        """An indicator with no way to resolve it is not usable."""
        for probe in catalogue():
            if probe.threshold is None:
                continue
            assert probe.needs, f"{probe.key} flags without naming any evidence"
            assert all(isinstance(kind, DocumentKind) for kind in probe.needs)

    def test_keys_are_unique(self):
        keys = [probe.key for probe in catalogue()]
        assert len(keys) == len(set(keys))
