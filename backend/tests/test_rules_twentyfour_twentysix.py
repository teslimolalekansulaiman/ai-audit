"""Rules 24 and 26: whether imports relate to what the business actually does.

    24 - standard-rated imports with VAT paid at Customs. Analyze whether the
         nature of imported purchases deducted in the VAT return is related to
         the taxpayer's business activity. If Article 50 applies the input VAT
         may not be deducted; if the nature of the purchases is not reflected
         in sales or is not proportionate to the level of sales, raise an
         observation.
    26 - the same analysis for imports with VAT deferred at Customs.

One question, not two. Whether a good relates to the business does not depend
on how its VAT was collected - the regime decides which box the tax sits in and
nothing else - so 24 and 26 are the same cause reached through two documents,
and raising them separately would put the same observation on the screen twice.
That is the fourth working rule, and it applies to rules as much as to rows.

The question splits differently, and along the line the first working rule
draws. *What the goods are* is meaning, and it is already the regulatory
sweep's: it reads the declarations' own descriptions, in whatever language they
are written, knows the activities the taxpayer is registered for, and applies
the articles' own criteria line by line. Writing a second, bespoke check for
that would tune a rule to a document instead of fixing a class of gap, and it
would need a closed list of what an import may be - which is the failure that
moved semantic classification out of deterministic code in the first place.

*Proportion* is arithmetic, and nothing was doing it. No probe touched the
border and none put two populations against each other, so the half of these
rules that Python can settle was the half with nothing behind it.

So: one probe, one comparison, and no threshold. The rule says "not
proportionate" and states no proportion, because the proportion turns on the
trade, the period and what was bought. A number written in to make the probe
conclusive would be a rule nobody wrote.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind
from app.probes import engine as probe_engine
from app.probes.catalogue import catalogue
from app.probes.spec import Probe, ProbeShape, ProbeStatus
from tests.spec_fixtures import context, declaration, import_register, register, row

KEY = "imports-against-sales"


@pytest.fixture(scope="module")
def probe() -> Probe:
    return next(p for p in catalogue() if p.key == KEY)


def cleared(number: str, value: str):
    return declaration(number, customs_value=Decimal(value), customs_duty=None, import_vat=None)


def sold(number: str, amount: str):
    return row(number, amount_excl_vat=Decimal(amount), vat_charged=None, total_incl_vat=None)


def measure(probe: Probe, *, imported: list[str], sales: list[str]):
    ctx = context(
        **{
            DatasetKind.CUSTOMS_IMPORT.value: import_register(
                [cleared(f"IMP-{i}", v) for i, v in enumerate(imported, 1)]
            ),
            DatasetKind.SALES_REGISTER.value: register([sold(f"INV-{i}", v) for i, v in enumerate(sales, 1)]),
        }
    )
    return probe_engine.execute(probe, ctx)


class TestTheHalfArithmeticCanSettle:
    def test_it_puts_the_border_against_the_sales(self, probe):
        found = measure(probe, imported=["40000.00"], sales=["100000.00"])
        assert found.metrics["left"] == "40000.00"
        assert found.metrics["right"] == "100000.00"
        assert found.measured == Decimal("-60000.00")

    def test_imports_far_above_sales_are_visible_in_the_figure(self, probe):
        """The case the rule is about: goods arriving in excess of anything sold."""
        found = measure(probe, imported=["500000.00"], sales=["20000.00"])
        assert found.measured == Decimal("480000.00")

    def test_both_sides_are_summed_by_the_engine(self, probe):
        found = measure(probe, imported=["10000.00", "15000.00"], sales=["8000.00", "9000.00"])
        assert found.metrics["left"] == "25000.00"
        assert found.metrics["right"] == "17000.00"
        assert found.measured == Decimal("8000.00")

    def test_it_names_how_many_rows_each_side_summed(self, probe):
        found = measure(probe, imported=["10000.00", "15000.00"], sales=["8000.00"])
        assert found.metrics["left_rows"] == "2"
        assert found.metrics["right_rows"] == "1"


class TestItStatesNoProportionNobodyWrote:
    def test_it_carries_no_threshold(self, probe):
        assert probe.threshold is None

    def test_it_measures_rather_than_flagging(self, probe):
        """MEASURED, on every case. The figure is the auditor's to read.

        A probe that flagged would be asserting a proportion the rule does not
        state and no authority supplies.
        """
        for imported, sales in ((["500000.00"], ["1000.00"]), (["1000.00"], ["500000.00"])):
            found = measure(probe, imported=imported, sales=sales)
            assert found.status is ProbeStatus.MEASURED

    def test_the_summary_states_the_figures_and_stops(self, probe):
        found = measure(probe, imported=["40000.00"], sales=["100000.00"])
        assert found.summary == "40,000.00 against 100,000.00, leaving -60,000.00."

    def test_the_rationale_says_a_large_figure_is_not_a_finding(self, probe):
        assert "only one of them is a problem" in probe.rationale


class TestOneQuestionRatherThanTwo:
    def test_the_regime_does_not_divide_it(self, probe):
        """Rules 24 and 26 differ only in how the tax was collected, which does
        not bear on whether a good relates to the business. One probe."""
        assert probe.where == ()
        assert len([p for p in catalogue() if p.dataset is DatasetKind.CUSTOMS_IMPORT]) == 1

    def test_it_reads_the_authority_record_rather_than_the_taxpayer_listing(self, probe):
        """Both rules say the declarations are not to be requested."""
        assert probe.dataset is DatasetKind.CUSTOMS_IMPORT
        assert probe.against.dataset is DatasetKind.SALES_REGISTER


class TestWhatItDoesNotClaimToAnswer:
    def test_it_measures_scale_and_says_nothing_about_what_the_goods_are(self, probe):
        """The other half of these rules, and it is not arithmetic.

        The rationale has to say so, because a probe reporting a large figure
        beside an article number would read as having tested the article.
        """
        assert "a question no arithmetic settles" in probe.rationale

    def test_it_names_what_would_settle_a_large_figure(self, probe):
        from app.domain.documents import DocumentKind

        assert DocumentKind.PURCHASE_INVOICE in probe.needs
        assert DocumentKind.CONTRACT in probe.needs

    def test_no_article_number_is_attached_to_it(self, probe):
        """An issue may have no regulatory basis; it may not have an invented
        one, and a probe is arithmetic rather than a reading of the law."""
        text = f"{probe.title} {probe.question} {probe.rationale}"
        assert "Article" not in text
        assert "Art." not in text


class TestItBehavesOnThinCases:
    def test_no_import_register_reports_not_run(self, probe):
        ctx = context(**{DatasetKind.SALES_REGISTER.value: register([sold("INV-1", "1000.00")])})
        found = probe_engine.execute(probe, ctx)
        assert found.status is ProbeStatus.NOT_RUN
        assert found.skipped_reason

    def test_no_sales_register_reports_not_run(self, probe):
        ctx = context(**{DatasetKind.CUSTOMS_IMPORT.value: import_register([cleared("IMP-1", "1000.00")])})
        found = probe_engine.execute(probe, ctx)
        assert found.status is ProbeStatus.NOT_RUN

    def test_an_empty_side_is_a_figure_rather_than_a_silence(self, probe):
        """Imports with no sales at all is the strongest form of the question,
        not a case the probe should decline."""
        found = measure(probe, imported=["40000.00"], sales=[])
        assert found.status is ProbeStatus.MEASURED
        assert found.measured == Decimal("40000.00")


class TestTheSpecSurvivesBeingStored:
    def test_it_round_trips_through_json(self, probe):
        """A round records what it ran, so it can be re-executed later with or
        without a model reachable."""
        again = Probe.from_json(probe.to_json())
        assert again.key == probe.key
        assert again.shape is ProbeShape.COMPARE
        assert again.against.dataset is probe.against.dataset
        assert again.against.measure is probe.against.measure
        assert again.threshold is None

    def test_it_reads_back_as_a_sentence(self, probe):
        assert probe.describe() == (
            "customs value of customs import, against amount excl vat of sales register"
        )


class TestTheOtherHalfIsAlreadySomebodysJob:
    """The claim this rule rests on, held by a test rather than by a comment.

    "What the imported goods are" is not built here because the regulatory
    sweep already does it. That is only true while the sweep can actually read
    a declaration and knows what the taxpayer does, so both are asserted: if
    either stops being true, these rules quietly stop being covered and this is
    where it surfaces.
    """

    def test_the_sweep_can_read_import_declarations(self):
        from app.ai import sweep

        assert DatasetKind.CUSTOMS_IMPORT in sweep._READABLE

    def test_a_declaration_reaches_the_classifier_with_its_own_words(self):
        """Whatever language the file states them in - the description is
        carried through as written, never normalised into a vocabulary."""
        from app.ai.sweep import _from_customs

        class Row:
            id = 1
            row_number = 2
            declaration_number = "IMP-0001"
            provisional_number = None
            trader_name = "A trader"
            description = "أجهزة ومعدات"

        line = _from_customs(Row())
        assert line.ref == "IMP-0001"
        assert line.description == "أجهزة ومعدات"

    def test_the_screener_is_told_what_the_taxpayer_is_registered_for(self):
        """Without it, "related to the business activity" has no business to
        be related to, and the model would be guessing at the trade."""
        from app.ai.sweep import Holdings

        assert "activities" in Holdings.__annotations__
