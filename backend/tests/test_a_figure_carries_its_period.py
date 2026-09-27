"""Two halves of one failure: the chat could not compute, and could not have said when.

An auditor asked the case chat to reconcile revenue in the books against
domestic sales against the taxpayer's own export listing. It answered about
three reconciliations the round had already run - one of them customs
declarations against the VAT return, which the case did not hold and which the
question never mentioned - and declined on the missing return.

It could have measured the bridge. The engine reads every one of those three
documents and a COMPARE probe sums one against another. What it could not do was
find out: `run_probe`, the investigator's tool, carries a spec description
generated from the parser - every shape, the COMPARE syntax, every document with
its columns. `measure`, which is chat's, carried one line naming none of it. Same
engine, manual removed, so the model fell back to the only comparisons it had
been shown: the ones a round happened to store.

And had it measured, it would have been worse. Nothing filters a probe to the
case's period, and nothing should - a question about a file is about that file.
But the register on that case covered the last quarter of 2025 and the audit
period was September 2026, so summing both sides would have produced a
difference exact to the halala and about nothing, with no sign on the figure that
the two documents were about different years. That is this engine's one real
virtue turned against the auditor, and it would have reached a taxpayer as a
shortfall to explain.

So the span travels with every figure, and whether it meets the period is settled
in Python rather than left for a reader to notice.
"""

from datetime import date
from decimal import Decimal

from app.investigation.enums import DatasetKind as K
from app.probes import engine
from app.probes.spec import Probe, Side
from app.probes.spec import ProbeField as F
from app.probes.spec import ProbeShape as S

from .spec_fixtures import account, case, row

D = Decimal


def probe(**kwargs) -> Probe:
    return Probe(**{"key": "k", "title": "t", "question": "q", **kwargs})


#: The fixture period is 2025-01-01 to 2025-03-31.
INSIDE = date(2025, 2, 10)
BEFORE = date(2024, 5, 4)
AFTER = date(2025, 11, 20)


class TestAFigureSaysWhichPeriodItCameFrom:
    def test_rows_inside_the_period_say_so(self):
        ctx = case(sales=[row(invoice_date=INSIDE)])
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "2025-02-10" in result.metrics["covers"]
        assert "inside the audit period" in result.metrics["covers"]
        assert "period_warning" not in result.metrics

    def test_a_register_from_another_year_is_reported_as_one(self):
        """The case that produced this. Nothing on the figure itself could say
        the file was about a different year, and the arithmetic is no less exact
        for being about the wrong one."""
        ctx = case(sales=[row(invoice_date=AFTER), row(number="INV-2", invoice_date=AFTER)])
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "entirely outside the audit period" in result.metrics["covers"]
        assert "different period" in result.metrics["period_warning"]

    def test_a_file_that_merely_overruns_is_not_called_outside(self):
        """A register that runs a few days past its period is an ordinary file.
        Reporting it in the same words as one about a different year would make
        the loud case unreadable."""
        ctx = case(sales=[row(invoice_date=INSIDE), row(number="INV-2", invoice_date=AFTER)])
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "runs outside the audit period" in result.metrics["covers"]
        assert "period_warning" not in result.metrics

    def test_the_span_is_the_earliest_and_latest_actually_summed(self):
        ctx = case(
            sales=[
                row(invoice_date=BEFORE),
                row(number="INV-2", invoice_date=INSIDE),
                row(number="INV-3", invoice_date=AFTER),
            ]
        )
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "2024-05-04 to 2025-11-20" in result.metrics["covers"]


class TestADocumentThatDatesNothingSaysThat:
    def test_a_trial_balance_reports_its_period_as_unknown(self):
        """Its rows are balances as at a date, not events on one. Reading a span
        off them is not possible, and assuming it is the audit period is the
        assumption this whole thing exists to catch."""
        ctx = case(books=[account(credit=D("5000.00"))])
        result = engine.execute(probe(dataset=K.TRIAL_BALANCE, shape=S.SUM, measure=F.PERIOD_CREDIT), ctx)
        assert "dates no rows" in result.metrics["covers"]
        assert "period_warning" not in result.metrics, "unknown is not the same as outside"

    def test_a_document_whose_dates_are_all_missing_says_so(self):
        ctx = case(sales=[row(invoice_date=None)])
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "carried a readable date" in result.metrics["covers"]


class TestBothSidesOfAComparisonCarryTheirOwn:
    def test_each_side_reports_its_own_span(self):
        """The whole point at this shape. One span for two documents would be
        the same figure hiding the same fault."""
        ctx = case(
            sales=[row(invoice_date=INSIDE)],
            purchases=[row(number="PINV-1", invoice_date=AFTER)],
        )
        result = engine.execute(
            probe(
                dataset=K.SALES_REGISTER,
                shape=S.COMPARE,
                measure=F.AMOUNT_EXCL_VAT,
                against=Side(dataset=K.PURCHASE_REGISTER, measure=F.AMOUNT_EXCL_VAT),
            ),
            ctx,
        )
        assert "inside the audit period" in result.metrics["covers"]
        assert "entirely outside" in result.metrics["against_covers"]

    def test_one_side_outside_warns_on_the_whole_difference(self):
        """Because the difference is what the auditor would quote, and it is the
        difference that means nothing."""
        ctx = case(
            sales=[row(invoice_date=INSIDE)],
            purchases=[row(number="PINV-1", invoice_date=AFTER)],
        )
        result = engine.execute(
            probe(
                dataset=K.SALES_REGISTER,
                shape=S.COMPARE,
                measure=F.AMOUNT_EXCL_VAT,
                against=Side(dataset=K.PURCHASE_REGISTER, measure=F.AMOUNT_EXCL_VAT),
            ),
            ctx,
        )
        assert "does not measure a shortfall" in result.metrics["period_warning"]

    def test_two_sides_inside_the_period_warn_about_nothing(self):
        ctx = case(
            sales=[row(invoice_date=INSIDE)],
            purchases=[row(number="PINV-1", invoice_date=INSIDE)],
        )
        result = engine.execute(
            probe(
                dataset=K.SALES_REGISTER,
                shape=S.COMPARE,
                measure=F.AMOUNT_EXCL_VAT,
                against=Side(dataset=K.PURCHASE_REGISTER, measure=F.AMOUNT_EXCL_VAT),
            ),
            ctx,
        )
        assert "period_warning" not in result.metrics

    def test_the_figures_themselves_are_untouched(self):
        """Coverage reports; it does not filter. A probe that quietly dropped
        rows outside the period would answer a question nobody asked, and the
        auditor could not tell which one it had answered."""
        ctx = case(sales=[row(invoice_date=INSIDE), row(number="INV-2", invoice_date=AFTER)])
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert result.measured == D("2000.00")
        assert result.rows_matched == 2


class TestNoPeriodOnTheCase:
    def test_a_case_with_no_period_states_the_span_and_claims_nothing(self):
        ctx = case(sales=[row(invoice_date=INSIDE)], period=(None, None))
        result = engine.execute(probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT), ctx)
        assert "states no audit period" in result.metrics["covers"]
        assert "period_warning" not in result.metrics


class TestChatsCalculatorCarriesTheSameManual:
    """The other half. The engine could always do this; chat could not find out.

    `run_probe` and `measure` are the same engine behind two schemas. The
    investigator's carries a description generated from the parser - every
    shape, the COMPARE syntax, every readable document and its columns - so that
    the two cannot drift. Chat's carried "The probe spec: dataset, shape,
    conditions, measure", which names no shape, no document and no way to put
    two documents against each other.

    So when an auditor asked chat to reconcile three figures, the model had the
    calculator and no manual for it, and answered from the only comparisons it
    had ever been shown: the ones a round happened to store.
    """

    def _spec_help(self, tool_name: str) -> str:
        from app.ai.tools import _TOOLS

        tool = next(item for item in _TOOLS if item.name == tool_name)
        return tool.schema()["parameters"]["properties"]["spec"]["description"]

    def test_both_probe_tools_describe_the_spec_identically(self):
        """Generated from the parser rather than written beside it, so a widened
        engine reaches both callers or neither."""
        assert self._spec_help("measure") == self._spec_help("run_probe")

    def test_chat_is_told_which_documents_it_can_read(self):
        """Including the three the auditor's question was about. A model that
        does not know a trial balance is readable will not ask about one, and
        nothing reports the question that was never put."""
        help_text = self._spec_help("measure")
        for dataset in ("TRIAL_BALANCE", "SALES_REGISTER", "TAXPAYER_EXPORTS", "CUSTOMS_EXPORT"):
            assert dataset in help_text, f"chat is not told it can read {dataset}"

    def test_chat_is_told_two_documents_can_be_put_against_each_other(self):
        help_text = self._spec_help("measure")
        assert "COMPARE" in help_text
        assert "against" in help_text

    def test_the_tool_says_a_comparison_is_what_a_reconciliation_question_needs(self):
        """The framing, not only the syntax. It used to say "when the auditor
        asks whether something holds" - a yes/no test - and "can you reconcile
        these three" does not read as one."""
        from app.ai.tools import _TOOLS

        measure = next(item for item in _TOOLS if item.name == "measure")
        assert "compare" in measure.description.lower()
        assert "reconciliation" in measure.description.lower()

    def test_the_spec_the_auditor_wanted_parses(self):
        """The three comparisons that question needed, none of which the
        catalogue holds. Each is a legal spec today - which is what makes the
        missing manual the whole of the defect."""
        from app.probes.spec import Probe

        for dataset, measure, against, against_measure in (
            ("TRIAL_BALANCE", "period_credit", "SALES_REGISTER", "amount_excl_vat"),
            ("SALES_REGISTER", "amount_excl_vat", "TAXPAYER_EXPORTS", "amount_excl_vat"),
            ("TRIAL_BALANCE", "period_credit", "TAXPAYER_EXPORTS", "amount_excl_vat"),
        ):
            Probe.from_json(
                {
                    "key": "k",
                    "title": "t",
                    "question": "q",
                    "dataset": dataset,
                    "shape": "COMPARE",
                    "measure": measure,
                    "against": {"dataset": against, "measure": against_measure},
                }
            )

    def test_the_measurement_hands_chat_the_period_as_a_sentence(self):
        """Not two dates for the model to compare - rule 3 puts that arithmetic
        in Python. The tool returns the finding, already made."""
        import inspect

        from app.ai import tools

        source = inspect.getsource(tools._measure)
        for key in ("covers", "against_covers", "period_warning"):
            assert f'"{key}"' in source, f"the measure tool drops {key}"
