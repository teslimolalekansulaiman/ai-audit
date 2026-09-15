"""What a probe is allowed to look at, and what it may put against what.

A probe is the only thing a model will ever author, so its vocabulary is the
ceiling on what the investigation can *test* - as opposed to what it can reason
about. That ceiling used to be nine columns of one register, and the gap between
the two was the real limit on the whole layer: an investigator that had worked
out the revenue in the books might be explained by exports could not build the
test, because nothing could read a trial balance. It could only pick from the
comparisons somebody wrote in advance.

Two properties are tested here and they pull against each other. The vocabulary
must be wide enough to express a question about any document on the case, and it
must stay closed - a field the named document does not carry is refused when the
spec is read, not answered with a clean zero when it is run. Those two look like
the same test and they are the opposite one.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind as K
from app.probes import engine
from app.probes.spec import (
    DATASET_FIELDS,
    NUMERIC_FIELDS,
    CompareOp,
    Condition,
    Probe,
    Side,
    SpecError,
    Threshold,
    ThresholdOp,
    attribute_for,
    fields_for,
)
from app.probes.spec import (
    ProbeField as F,
)
from app.probes.spec import (
    ProbeShape as S,
)

from .spec_fixtures import account, bank, bank_line, case, declaration, import_register, ledger, row

D = Decimal


def probe(**kwargs) -> Probe:
    base = dict(key="k", title="t", question="q")
    return Probe(**{**base, **kwargs})


class TestEveryDocumentIsReachable:
    """The widening. Before this, a question about a bank narrative or an
    account movement could be reasoned about and never asked."""

    @pytest.mark.parametrize(
        "dataset",
        [
            K.SALES_REGISTER,
            K.PURCHASE_REGISTER,
            K.BANK_STATEMENT,
            K.TRIAL_BALANCE,
            K.CUSTOMS_IMPORT,
            K.CUSTOMS_EXPORT,
        ],
    )
    def test_each_document_carries_columns_a_probe_can_read(self, dataset):
        assert fields_for(dataset), dataset

    @pytest.mark.parametrize(
        "dataset",
        [K.SALES_REGISTER, K.BANK_STATEMENT, K.TRIAL_BALANCE, K.CUSTOMS_IMPORT],
    )
    def test_each_document_carries_something_that_can_be_summed(self, dataset):
        assert fields_for(dataset) & NUMERIC_FIELDS, dataset

    def test_a_bank_question_can_be_asked(self):
        found = engine.execute(
            probe(dataset=K.BANK_STATEMENT, shape=S.SUM, measure=F.DEPOSIT_AMOUNT),
            case(statement=bank([bank_line(deposit_amount=D("5000")), bank_line(deposit_amount=D("120"))])),
        )
        assert found.measured == D("5120.00")

    def test_a_ledger_question_can_be_asked(self):
        found = engine.execute(
            probe(dataset=K.TRIAL_BALANCE, shape=S.SUM, measure=F.PERIOD_CREDIT),
            case(
                books=ledger([account(credit=D("4200000.00")), account(code="4100", credit=D("112000.00"))])
            ),
        )
        assert found.measured == D("4312000.00")

    def test_a_customs_question_can_be_asked(self):
        found = engine.execute(
            probe(dataset=K.CUSTOMS_IMPORT, shape=S.SUM, measure=F.IMPORT_VAT),
            case(declarations=import_register([declaration(), declaration(number="BAY-2")])),
        )
        assert found.measured == D("3000.00")

    def test_a_confirmed_account_role_reads_as_the_word_an_auditor_uses(self):
        """And an unconfirmed one reads as absent, which is the state the
        confirm gate exists for - a role a model proposed and nobody settled is
        not one a question may be answered on."""
        from app.domain.accounts import AccountRole

        ctx = case(
            books=ledger(
                [
                    account(code="4000", name="Sales", credit=D("100.00"), role=AccountRole.REVENUE_TRADING),
                    account(code="4900", name="Suspense", credit=D("900.00")),
                ]
            )
        )
        found = engine.execute(
            probe(
                dataset=K.TRIAL_BALANCE,
                shape=S.SUM,
                measure=F.PERIOD_CREDIT,
                where=(Condition(field=F.ACCOUNT_ROLE, op=CompareOp.NOT_NULL),),
            ),
            ctx,
        )
        assert found.measured == D("100.00")

    def test_the_role_field_is_named_for_what_it_holds(self):
        """`role` alone would be opaque in a spec read back in two years."""
        assert attribute_for(F.ACCOUNT_ROLE) == "role"


class TestTheVocabularyStaysClosed:
    """Wider is only safe while out-of-vocabulary is still refused. A bank
    statement asked for an invoice number would match nothing and report a
    clean zero - which reads exactly like a question that was asked and found
    nothing, and is the other thing entirely."""

    def test_a_column_the_document_does_not_carry_is_refused(self):
        with pytest.raises(SpecError, match="invoice_number"):
            probe(
                dataset=K.BANK_STATEMENT,
                shape=S.COUNT,
                where=(Condition(field=F.INVOICE_NUMBER, op=CompareOp.NOT_NULL),),
            )

    def test_a_measure_from_another_document_is_refused(self):
        with pytest.raises(SpecError, match="period_debit"):
            probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.PERIOD_DEBIT)

    def test_a_grouping_column_from_another_document_is_refused(self):
        with pytest.raises(SpecError, match="hs_code"):
            probe(dataset=K.TRIAL_BALANCE, shape=S.DISTINCT, group_by=F.HS_CODE)

    def test_a_document_no_probe_can_read_is_refused(self):
        with pytest.raises(SpecError, match="cannot read"):
            probe(dataset=K.VAT_RETURN, shape=S.COUNT)

    def test_refusal_happens_when_the_spec_is_read_not_when_it_runs(self):
        """So a stored spec that cannot be executed as written never re-runs."""
        with pytest.raises(SpecError):
            Probe.from_json(
                {
                    "key": "k",
                    "dataset": K.BANK_STATEMENT.value,
                    "shape": S.SUM.value,
                    "measure": F.VAT_CHARGED.value,
                }
            )

    def test_every_declared_field_belongs_to_at_least_one_document(self):
        """A field reachable from nothing is a word in the vocabulary that can
        never be used, and a model will eventually try to use it."""
        placed = set().union(*DATASET_FIELDS.values())
        assert not set(F) - placed


class TestOneThingAgainstAnother:
    """The shape that lets the investigation test its own cross-document
    reasoning rather than pick from bridges written in advance."""

    def _machinery(self):
        return case(
            declarations=import_register(
                [
                    declaration(
                        number="BAY-1",
                        description="Industrial machinery - press line",
                        customs_value=D("800000.00"),
                    ),
                    declaration(
                        number="BAY-2", description="Raw plastic pellets", customs_value=D("120000.00")
                    ),
                ]
            ),
            books=ledger(
                [
                    account(code="1500", name="Plant and equipment", debit=D("735000.00")),
                    account(code="4000", name="Sales revenue", credit=D("4200000.00")),
                ]
            ),
        )

    def _comparison(self, **kwargs):
        return probe(
            dataset=K.CUSTOMS_IMPORT,
            shape=S.COMPARE,
            measure=F.CUSTOMS_VALUE,
            where=(Condition(field=F.DESCRIPTION, op=CompareOp.CONTAINS, value="machinery"),),
            against=Side(
                dataset=K.TRIAL_BALANCE,
                measure=F.PERIOD_DEBIT,
                where=(Condition(field=F.ACCOUNT_NAME, op=CompareOp.CONTAINS, value="plant"),),
            ),
            **kwargs,
        )

    def test_it_leaves_the_residual_between_two_documents(self):
        """Capital imports against fixed-asset additions. What is left is the
        freight, installation and timing question - and nothing predefined
        computed it."""
        found = engine.execute(self._comparison(), self._machinery())
        assert found.measured == D("65000.00")

    def test_both_sides_are_reported_so_the_difference_can_be_checked(self):
        found = engine.execute(self._comparison(), self._machinery())
        assert found.metrics["left"] == "800000.00"
        assert found.metrics["right"] == "735000.00"

    def test_a_threshold_decides_whether_the_residual_is_worth_raising(self):
        within = engine.execute(
            self._comparison(threshold=Threshold(op=ThresholdOp.GT, value=D("100000"))),
            self._machinery(),
        )
        assert not within.flagged
        flagged = engine.execute(
            self._comparison(threshold=Threshold(op=ThresholdOp.GT, value=D("1000"))),
            self._machinery(),
        )
        assert flagged.flagged

    def test_a_comparison_needs_a_second_side(self):
        with pytest.raises(SpecError, match="second population"):
            probe(dataset=K.CUSTOMS_IMPORT, shape=S.COMPARE, measure=F.CUSTOMS_VALUE)

    def test_a_shape_that_compares_nothing_refuses_a_second_side(self):
        with pytest.raises(SpecError, match="compares nothing"):
            probe(
                dataset=K.SALES_REGISTER,
                shape=S.SUM,
                measure=F.AMOUNT_EXCL_VAT,
                against=Side(dataset=K.TRIAL_BALANCE, measure=F.PERIOD_CREDIT),
            )

    def test_the_other_side_is_checked_against_its_own_document(self):
        with pytest.raises(SpecError, match="does not carry"):
            Side(dataset=K.TRIAL_BALANCE, measure=F.CUSTOMS_VALUE)

    def test_a_missing_document_on_either_side_is_not_run(self):
        """Never a zero. A comparison against a file nobody supplied has not
        been answered."""
        found = engine.execute(
            self._comparison(),
            case(declarations=import_register([declaration(description="machinery")])),
        )
        assert found.status.value == "NOT_RUN"
        assert "Trial Balance" in found.summary

    def test_it_reads_back_as_a_sentence_naming_both_sides(self):
        assert "against period debit of trial balance" in self._comparison().describe()

    def test_it_round_trips_through_what_a_round_stored(self):
        original = self._comparison(threshold=Threshold(op=ThresholdOp.GT, value=D("1000")))
        assert Probe.from_json(original.to_json()) == original


class TestTheDetailShowsWhyARowIsThere:
    def test_the_columns_shown_are_the_ones_the_question_named(self):
        """A fixed four register columns was fine while a probe could only read
        a register, and is a crash on a bank line."""
        found = engine.execute(
            probe(
                dataset=K.BANK_STATEMENT,
                shape=S.SUM,
                measure=F.DEPOSIT_AMOUNT,
                where=(Condition(field=F.DESCRIPTION, op=CompareOp.CONTAINS, value="rent"),),
            ),
            case(statement=bank([bank_line(description="Rent received", deposit_amount=D("5000"))])),
        )
        assert found.detail
        assert set(found.detail[0].values) == {"deposit_amount", "description"}

    def test_a_register_question_still_shows_register_columns(self):
        found = engine.execute(
            probe(dataset=K.SALES_REGISTER, shape=S.SUM, measure=F.AMOUNT_EXCL_VAT),
            case(sales=[row()]),
        )
        assert found.detail[0].values == {"amount_excl_vat": "1000.00"}


class TestTheModelIsToldWhatItMayAsk:
    """Widening the engine without telling the model widens nothing, and the
    failure is silent in the expensive direction: a model told a document is
    unreadable never asks about it, and nothing reports a question that was
    never put."""

    def test_the_tool_names_every_document_a_probe_can_read(self):
        from app.ai.tools import _probe_spec_help

        help_text = _probe_spec_help()
        for dataset in DATASET_FIELDS:
            assert dataset.value in help_text, dataset

    def test_the_tool_names_every_shape_the_parser_accepts(self):
        from app.ai.tools import _probe_spec_help

        help_text = _probe_spec_help()
        for shape in S:
            assert shape.value in help_text, shape

    def test_the_tool_says_a_comparison_takes_a_second_side(self):
        from app.ai.tools import _probe_spec_help

        assert "against" in _probe_spec_help()

    def test_the_description_no_longer_claims_probes_are_register_only(self):
        from app.ai.tools import Capability, tools_for

        probe_tool = next(t for t in tools_for(Capability.INVESTIGATOR) if t.name == "run_probe")
        assert "any document" in probe_tool.description
