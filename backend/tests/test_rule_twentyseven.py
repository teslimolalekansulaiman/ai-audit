"""Rule 27: exports cleared at the border against exports declared on the return.

    Compare the total export value with the amount disclosed as export sales in
    the VAT return. If the amount reported in the VAT return is higher, ask
    about the difference.

The comparison was in the catalogue and produced a figure on no case ever. It
was held by a precondition asking for zero-rated sales to be separated into
exported goods and everything else - and the return already separates them.
Exports are box 4, apart from zero-rated domestic sales in box 3, and the
builder read box 4 from the day it was written. The analysis was waiting on
something it did not need.

What box 4 does hold besides goods is exported services and international
transport, which leave no declaration behind because nothing crossed a border
to be declared. That is narrow enough to name, and naming it is the difference
between a comparison that bounds a question and one that declines to ask it.

So it runs, and one direction is the question the schedule asks:

    the box above customs   part of the export claim rests on no declaration.
                            Ordinary where services were exported, and the
                            Art. 33 evidence question where they were not
    customs above the box   goods left the country and appear nowhere in what
                            the taxpayer declared *as exports* - which the
                            schedule does not ask about, and which has ordinary
                            causes that say nothing about the return: an agent
                            or the customer's own declaration, a shipment and
                            its invoice in different periods, customs value
                            against commercial value. The goods may equally be
                            declared and simply not as exports, carrying tax in
                            full, which is the opposite of a shortfall.

Both were reported as differences for a while, and the second is a real lead -
goods that reached no declaration at all are a missing sale. It is the wrong
comparison to chase it on. The sales register is where a missing sale shows,
and the export register is already put against it; raising it here as well
would be the same cause twice, one of them against the document that cannot
answer it.

Neither direction is a finding, and nothing here decides which cause applies.
The residual is the population to work.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.investigation.enums import (
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from app.investigation.shapes import Stored, shapes_for
from app.rules.recon_catalogue import CATALOGUE, Asks
from app.rules.recon_runner import run
from app.rules.triangle import SourceKey
from tests.spec_fixtures import case, declaration, export_register, vat_return


def shipment(number: str, value: str):
    """One export declaration. Nothing is charged on the way out."""
    return declaration(
        number,
        customs_value=Decimal(value),
        customs_duty=None,
        import_vat=None,
        origin_country="SA",
        destination_country="AE",
    )


def exported(*values: str):
    return export_register([shipment(f"EXP-{i:04d}", value) for i, value in enumerate(values, 1)])


def result(*, box: str | None, register):
    """The exports comparison, on a case holding a return and a register."""
    amounts = {} if box is None else {"exports": Decimal(box)}
    found = run(
        case(returned=vat_return(amounts=amounts), exports=register),
        specs=tuple(spec for spec in CATALOGUE if spec.kind is ReconciliationKind.EXPORTS_VS_RETURN),
    )
    assert len(found) == 1
    return found[0]


class TestItRunsAtAll:
    """The regression that matters most: it used to report nothing, always."""

    def test_a_case_with_both_documents_produces_figures(self):
        found = result(box="10000.00", register=exported("10000.00"))
        assert found.ran
        assert found.bridge is not None
        assert found.blocked is None

    def test_the_precondition_that_held_it_is_gone(self):
        spec = next(s for s in CATALOGUE if s.kind is ReconciliationKind.EXPORTS_VS_RETURN)
        assert spec.needs == ()

    def test_no_catalogue_entry_still_declares_it(self):
        """It guarded one comparison and that comparison did not need it."""
        keys = {condition.key for spec in CATALOGUE for condition in spec.needs}
        assert "GOODS_EXPORTS_ISOLATED" not in keys


class TestWhatTheFiguresSay:
    def test_agreement_is_reported_as_agreement(self):
        found = result(box="10000.00", register=exported("6000.00", "4000.00"))
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.unexplained == Decimal("0.00")

    def test_valuation_noise_is_inside_tolerance(self):
        """Customs assesses a value the commercial invoice never stated."""
        found = result(box="10000.00", register=exported("9999.50"))
        assert found.status is ReconciliationStatus.MATCHED

    def test_the_box_above_customs_is_the_unsupported_claim(self):
        """Rule 27's own direction. The residual is what no declaration backs."""
        found = result(box="50000.00", register=exported("30000.00"))
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == Decimal("20000.00")

    def test_customs_above_the_box_is_not_this_rules_question(self):
        """The schedule asks only where the return is higher. Goods that left
        the country and are not in the export box may be declared as ordinary
        taxed supplies, shipped on somebody else's declaration, or invoiced in
        another period - none of which is a shortfall on the return."""
        found = result(box="30000.00", register=exported("50000.00"))
        assert found.status is ReconciliationStatus.EXPLAINED

    def test_and_says_so_rather_than_going_quiet(self):
        """A direction closed without a reason reads as a comparison nobody
        looked at. The note is what makes it a stated answer."""
        found = result(box="30000.00", register=exported("50000.00"))
        assert found.notes, "the ordinary direction concluded with no reason given"
        assert "the schedule asks only where the return is higher" in found.notes[0].lower()

    def test_the_figures_are_still_the_figures(self):
        """Closed as ordinary, not closed over. An auditor reading the row sees
        what customs cleared against what the box declared, and can disagree."""
        found = result(box="30000.00", register=exported("50000.00"))
        assert found.bridge.unexplained == Decimal("-20000.00")
        assert found.bridge.declared == Decimal("30000.00")
        assert found.bridge.reconstructed == Decimal("50000.00")

    def test_the_lead_it_sets_down_is_picked_up_elsewhere(self):
        """Goods reaching no declaration at all is a missing sale, and the
        register is where a missing sale shows. Closing the direction here is
        only defensible because that comparison exists and asks it: declarations
        standing above the sales that charged no VAT. Untaxed sales above the
        declarations are exempt and domestic zero-rated supplies, which is what
        they are, and that direction is the one it does not ask."""
        other = next(s for s in CATALOGUE if s.kind is ReconciliationKind.EXPORTS_VS_SALES)
        assert other.asks in (Asks.EITHER_WAY, Asks.SECOND_ABOVE)
        assert "missing sale" in other.means

    def test_the_two_directions_are_distinguishable_by_sign(self):
        """A screen that printed the magnitude alone would present the two as
        one, and they are not one: an unsupported claim and an export declared
        as something else are answered by different evidence - and under this
        rule only the first is answered at all."""
        over = result(box="50000.00", register=exported("30000.00"))
        under = result(box="30000.00", register=exported("50000.00"))
        assert over.bridge.unexplained > 0 > under.bridge.unexplained


class TestNothingClosesTheGap:
    """The failure this comparison would fail into if it tried to be tidy.

    The services component of the box is real and its size is unknown. An
    explanatory item carrying the residual would balance the bridge and report
    a match - turning the one question this exists to raise into a clean
    screen, which is the false pass the second working rule exists to prevent.
    """

    def test_a_difference_is_never_explained_away(self):
        found = result(box="50000.00", register=exported("30000.00"))
        assert found.bridge.items == []
        assert found.bridge.explained == Decimal("0.00")

    def test_a_real_difference_never_reports_matched(self):
        for box, cleared in (("50000.00", "30000.00"), ("30000.00", "50000.00")):
            found = result(box=box, register=exported(cleared))
            assert found.status is not ReconciliationStatus.MATCHED


class TestAnAbsenceIsNotADifference:
    def test_a_return_that_states_no_export_box_is_not_a_shortfall(self):
        """Zero against the register would read as every export undeclared.

        A box left blank and a box stating nil are different claims, and only
        the file knows which this is.
        """
        found = result(box=None, register=exported("30000.00"))
        assert found.status is ReconciliationStatus.NOT_RUN
        assert found.blocked is not None
        assert "not stated" in found.blocked.says

    def test_no_export_register_names_the_document_to_ask_for(self):
        found = run(
            case(returned=vat_return(amounts={"exports": Decimal("30000.00")})),
            specs=tuple(spec for spec in CATALOGUE if spec.kind is ReconciliationKind.EXPORTS_VS_RETURN),
        )[0]
        assert found.status is ReconciliationStatus.NOT_RUN
        assert found.blocked is not None
        assert found.blocked.can_be_requested

    def test_an_empty_register_still_compares(self):
        """Nil exports cleared against a stated box is a real comparison, and
        the strongest one this makes: nothing at all left the country."""
        found = result(box="30000.00", register=export_register([]))
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == Decimal("30000.00")


@pytest.fixture(scope="module")
def spec():
    return next(s for s in CATALOGUE if s.kind is ReconciliationKind.EXPORTS_VS_RETURN)


class TestWhatItSaysAboutItself:
    def test_it_says_the_residual_is_not_an_error(self, spec):
        assert "bounds a population rather than measuring an error" in spec.means

    def test_it_names_the_component_customs_cannot_evidence(self, spec):
        """The reason this is a bound. Left unnamed, an auditor reads the
        residual as unsupported zero rating and it is routinely services."""
        assert any("services" in sentence.lower() for sentence in spec.explains)

    def test_the_figures_name_where_they_came_from(self):
        found = result(box="10000.00", register=exported("6000.00", "4000.00"))
        assert "exports box" in found.bridge.declared_source
        assert "2 declaration line(s)" in found.bridge.reconstructed_source

    def test_it_carries_the_articles_it_may_engage(self, spec):
        """Tags the regulatory layer retrieves on, never a citation on the
        difference itself - the law does not say to reconcile two documents."""
        assert spec.legal == ("Art. 32", "Art. 33")

    def test_nothing_in_it_assumes_a_taxpayer_or_a_sector(self, spec):
        prose = " ".join((spec.why, spec.means, spec.next_step, *spec.explains)).lower()
        for word in ("school", "hospital", "retail", "restaurant", "saudi arabia", "acme"):
            assert word not in prose


class TestItClosesTheExportTriangle:
    """The part of this that is worth more than the comparison itself.

    The export shape - the return, the sales register and the export
    declarations - has been declared since the shapes module was written, and
    its third edge is this comparison. With that edge permanently held, the
    picture had two solid sides and a dashed one, which is the shape that
    cannot break a tie: two sources disagreeing and no third to say which of
    them is the odd one out.

    Closing it is what turns "the register and the return differ" into "the
    register and the declarations agree and the return does not", and no pair
    of two-way reconciliations produces that sentence.
    """

    @staticmethod
    def export_shape(stored):
        return next(
            shape
            for shape in shapes_for(
                ReconciliationSide.BORDER,
                {
                    DatasetKind.VAT_RETURN,
                    DatasetKind.SALES_REGISTER,
                    DatasetKind.CUSTOMS_EXPORT,
                },
                stored,
            )
            if shape.key == "BORDER_EXPORTS"
        )

    @staticmethod
    def agreed(kind, unexplained="0.00"):
        return Stored(
            kind=kind,
            status=ReconciliationStatus.MATCHED,
            unexplained=Decimal(unexplained),
        )

    def test_all_three_edges_draw(self):
        shape = self.export_shape(
            {
                ReconciliationKind.SALES: self.agreed(ReconciliationKind.SALES),
                ReconciliationKind.EXPORTS_VS_SALES: self.agreed(ReconciliationKind.EXPORTS_VS_SALES),
                ReconciliationKind.EXPORTS_VS_RETURN: self.agreed(ReconciliationKind.EXPORTS_VS_RETURN),
            }
        )
        assert [leg.drawn for leg in shape.legs] == [True, True, True]

    def test_the_edge_this_rule_supplies_is_no_longer_held(self):
        """It reported NOT_COMPARABLE on every case, which drew as held."""
        shape = self.export_shape(
            {
                ReconciliationKind.SALES: self.agreed(ReconciliationKind.SALES),
                ReconciliationKind.EXPORTS_VS_SALES: self.agreed(ReconciliationKind.EXPORTS_VS_SALES),
                ReconciliationKind.EXPORTS_VS_RETURN: self.agreed(ReconciliationKind.EXPORTS_VS_RETURN),
            }
        )
        edge = next(leg for leg in shape.legs if leg.kind is ReconciliationKind.EXPORTS_VS_RETURN)
        assert edge.held == ""
        assert edge.drawn

    def test_two_agreeing_and_one_not_names_the_odd_source_out(self):
        """The whole point of the third edge.

        The register agrees with the declarations and the return agrees with
        neither: the goods and the books tell one story and the declaration
        tells another, which points at how the return was prepared.
        """
        shape = self.export_shape(
            {
                ReconciliationKind.SALES: Stored(
                    kind=ReconciliationKind.SALES,
                    status=ReconciliationStatus.UNEXPLAINED,
                    unexplained=Decimal("20000.00"),
                ),
                ReconciliationKind.EXPORTS_VS_SALES: self.agreed(ReconciliationKind.EXPORTS_VS_SALES),
                ReconciliationKind.EXPORTS_VS_RETURN: Stored(
                    kind=ReconciliationKind.EXPORTS_VS_RETURN,
                    status=ReconciliationStatus.UNEXPLAINED,
                    unexplained=Decimal("20000.00"),
                ),
            }
        )
        agreeing = [leg for leg in shape.legs if leg.agrees is True]
        disagreeing = [leg for leg in shape.legs if leg.agrees is False]
        assert len(agreeing) == 1
        assert len(disagreeing) == 2
        # Both disagreeing edges touch the return, and the one edge that does
        # not touch it is the one that agrees.
        assert all(SourceKey.RETURN in (leg.left, leg.right) for leg in disagreeing)
        assert SourceKey.RETURN not in (agreeing[0].left, agreeing[0].right)
