"""Rules 23 and 25: the two import regimes, each against the box that declares it.

    23 - standard-rated imports with VAT paid at Customs. Compare the total
         import value on which VAT was calculated at Customs with the import
         value deducted in the VAT return. If the amount in the VAT return is
         higher, ask the taxpayer for clarification.
    25 - the same comparison for imports with VAT deferred at Customs.

Two rules and not one, because the return holds two boxes and the tax moves
differently through each. VAT collected at the border is paid and then
reclaimed; VAT deferred is declared and reclaimed in the same return and never
leaves the taxpayer's hands. A single comparison against both boxes together
would net one regime's shortfall against the other's excess and report a case
that ties - which is why the platform had no such comparison rather than one
combined one.

Which regime a declaration is under is read from whether the border collected
tax on it. That is a figure the file states, not a judgement about what the
goods were, so it belongs in Python.

The platform already compared import *VAT* against the return. It had never
compared import *value*, which is what both of these rules ask for and what an
excess deduction actually shows up in.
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
from app.investigation.shapes import Stored, splits_for
from app.rules.recon_catalogue import CATALOGUE
from app.rules.recon_runner import run
from app.rules.triangle import SourceKey
from tests.spec_fixtures import case, declaration, import_register, vat_return

PAID = ReconciliationKind.IMPORTS_PAID_VS_RETURN
DEFERRED = ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN


def cleared(number: str, value: str, *, vat: str | None, duty: str = "0.00"):
    """One declaration. ``vat=None`` is a file that states nothing at all."""
    return declaration(
        number,
        customs_value=Decimal(value),
        customs_duty=Decimal(duty),
        import_vat=None if vat is None else Decimal(vat),
    )


def results(*, box8: str | None = None, box9: str | None = None, register):
    amounts = {}
    if box8 is not None:
        amounts["imports_vat_at_customs"] = Decimal(box8)
    if box9 is not None:
        amounts["imports_reverse_charge"] = Decimal(box9)
    found = run(
        case(returned=vat_return(amounts=amounts), declarations=register),
        specs=tuple(spec for spec in CATALOGUE if spec.kind in (PAID, DEFERRED)),
    )
    return {item.kind: item for item in found}


class TestTheRegimesAreSplitByWhatTheBorderCollected:
    def test_a_declaration_carrying_tax_belongs_to_the_paid_box(self):
        found = results(
            box8="10000.00",
            box9="0.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="1500.00")]),
        )
        assert found[PAID].status is ReconciliationStatus.MATCHED
        assert found[PAID].bridge.reconstructed == Decimal("10000.00")
        assert found[DEFERRED].bridge.reconstructed == Decimal("0.00")

    def test_a_declaration_carrying_none_belongs_to_the_deferred_box(self):
        found = results(
            box8="0.00",
            box9="10000.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="0.00")]),
        )
        assert found[DEFERRED].status is ReconciliationStatus.MATCHED
        assert found[DEFERRED].bridge.reconstructed == Decimal("10000.00")
        assert found[PAID].bridge.reconstructed == Decimal("0.00")

    def test_a_mixed_register_splits(self):
        found = results(
            box8="30000.00",
            box9="20000.00",
            register=import_register(
                [
                    cleared("IMP-1", "18000.00", vat="2700.00"),
                    cleared("IMP-2", "12000.00", vat="1800.00"),
                    cleared("IMP-3", "20000.00", vat="0.00"),
                ]
            ),
        )
        assert found[PAID].bridge.reconstructed == Decimal("30000.00")
        assert found[DEFERRED].bridge.reconstructed == Decimal("20000.00")
        assert found[PAID].status is ReconciliationStatus.MATCHED
        assert found[DEFERRED].status is ReconciliationStatus.MATCHED

    def test_the_two_regimes_are_never_netted_against_each_other(self):
        """The reason these are two comparisons and not one.

        Ten thousand claimed on the paid box that nothing supports, and ten
        thousand cleared under deferral that the return never declared. Added
        together the case ties exactly. Kept apart, the paid excess stays a
        question and the deferred shortfall keeps its own figure - which the
        schedule does not ask about, since under deferral it asks only where
        the return is higher.
        """
        found = results(
            box8="10000.00",
            box9="0.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="0.00")]),
        )
        assert found[PAID].status is ReconciliationStatus.UNEXPLAINED
        assert found[DEFERRED].status is ReconciliationStatus.EXPLAINED
        assert found[PAID].bridge.unexplained == Decimal("10000.00")
        assert found[DEFERRED].bridge.unexplained == Decimal("-10000.00")


class TestTheDirectionTheRuleAsksAbout:
    def test_the_box_above_the_declarations_is_the_unsupported_deduction(self):
        """Rule 23's own direction: value deducted that no clearance supports."""
        found = results(
            box8="50000.00",
            register=import_register([cleared("IMP-1", "30000.00", vat="4500.00")]),
        )
        assert found[PAID].status is ReconciliationStatus.UNEXPLAINED
        assert found[PAID].bridge.unexplained == Decimal("20000.00")

    def test_declarations_above_the_box_are_imports_never_deducted(self):
        """The other direction, and it is not a question.

        It costs the taxpayer the input tax rather than the authority the output
        tax, which is what rule 23's own action says by asking only "if the
        amount in the VAT return is higher" - quoted at the top of this file.
        The catalogue says the same twice over: "the direction worth asking
        about" and a next step written for that direction alone.

        The residual is untouched - it is still -20,000, and the sign is what
        tells the two directions apart. What changed is the conclusion drawn
        from it. This asserted UNEXPLAINED because that is what the engine did,
        before the direction the rule states was declared on the spec.
        """
        found = results(
            box8="30000.00",
            register=import_register([cleared("IMP-1", "50000.00", vat="7500.00")]),
        )
        assert found[PAID].status is ReconciliationStatus.EXPLAINED
        assert found[PAID].bridge.unexplained == Decimal("-20000.00")
        assert "cost the taxpayer the input tax" in found[PAID].notes[0]

    def test_the_deferred_regime_reads_the_same_way(self):
        found = results(
            box9="50000.00",
            register=import_register([cleared("IMP-1", "30000.00", vat="0.00")]),
        )
        assert found[DEFERRED].bridge.unexplained == Decimal("20000.00")


class TestDutyIsNamedRatherThanAssumed:
    """The border assesses duty on top of the value and the tax base includes
    it. Whether the taxpayer put the bare value or the assessed base in the box
    is a property of how they complete the form, and deciding that for them
    would be inventing an accounting convention."""

    def test_duty_appears_as_its_own_item(self):
        found = results(
            box8="11000.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="1650.00", duty="1000.00")]),
        )
        bridge = found[PAID].bridge
        assert [item.amount for item in bridge.items] == [Decimal("1000.00")]
        assert "Duty assessed at the border" in bridge.items[0].label

    def test_a_box_stating_the_assessed_base_closes_on_the_duty(self):
        found = results(
            box8="11000.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="1650.00", duty="1000.00")]),
        )
        assert found[PAID].status is ReconciliationStatus.EXPLAINED
        assert found[PAID].bridge.unexplained == Decimal("0.00")

    def test_a_box_stating_the_bare_value_leaves_the_duty_outstanding(self):
        """Read as a difference, which is what it is: the auditor decides."""
        found = results(
            box8="10000.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="1650.00", duty="1000.00")]),
        )
        assert found[PAID].bridge.unexplained == Decimal("-1000.00")

    def test_no_duty_adds_no_item(self):
        found = results(
            box8="10000.00",
            register=import_register([cleared("IMP-1", "10000.00", vat="1500.00")]),
        )
        assert found[PAID].bridge.items == []


class TestAColumnTheFileDoesNotCarry:
    def test_a_register_with_no_vat_column_splits_nothing(self):
        """Every line would look like a deferral.

        That would put the whole population against the wrong box and report
        the paid box as entirely unsupported - a confident finding drawn from
        a column the export happened not to include.
        """
        register = import_register([cleared("IMP-1", "10000.00", vat=None)], missing=("import_vat",))
        found = results(box8="10000.00", box9="0.00", register=register)
        for kind in (PAID, DEFERRED):
            assert found[kind].status is ReconciliationStatus.NOT_RUN
            assert found[kind].blocked is not None

    def test_a_blank_line_joins_neither_regime(self):
        """A blank silently read as a nil moves value into the deferred box and
        reports a deduction the taxpayer never claimed."""
        found = results(
            box8="10000.00",
            box9="0.00",
            register=import_register(
                [
                    cleared("IMP-1", "10000.00", vat="1500.00"),
                    cleared("IMP-2", "7000.00", vat=None),
                ]
            ),
        )
        assert found[PAID].bridge.reconstructed == Decimal("10000.00")
        assert found[DEFERRED].bridge.reconstructed == Decimal("0.00")

    def test_the_basis_says_how_many_lines_each_side_summed(self):
        found = results(
            box8="30000.00",
            register=import_register(
                [
                    cleared("IMP-1", "18000.00", vat="2700.00"),
                    cleared("IMP-2", "12000.00", vat="1800.00"),
                    cleared("IMP-3", "20000.00", vat="0.00"),
                ]
            ),
        )
        assert "2 declaration line(s)" in found[PAID].bridge.reconstructed_source
        assert "1 declaration line(s)" in found[DEFERRED].bridge.reconstructed_source


class TestAnAbsenceIsNotADifference:
    def test_a_return_stating_no_import_box_is_not_a_shortfall(self):
        found = results(register=import_register([cleared("IMP-1", "10000.00", vat="1500.00")]))
        assert found[PAID].status is ReconciliationStatus.NOT_RUN
        assert "not stated" in found[PAID].blocked.says

    def test_no_import_register_names_the_document_to_ask_for(self):
        found = run(
            case(returned=vat_return(amounts={"imports_vat_at_customs": Decimal("10000.00")})),
            specs=tuple(spec for spec in CATALOGUE if spec.kind is PAID),
        )[0]
        assert found.status is ReconciliationStatus.NOT_RUN
        assert found.blocked.can_be_requested


class TestWhatTheySayAboutThemselves:
    @pytest.mark.parametrize("kind", [PAID, DEFERRED])
    def test_each_runs_today(self, kind):
        spec = next(s for s in CATALOGUE if s.kind is kind)
        assert spec.needs == ()
        assert spec.availability.value == "READY"

    @pytest.mark.parametrize("kind", [PAID, DEFERRED])
    def test_each_carries_the_article_it_may_engage(self, kind):
        spec = next(s for s in CATALOGUE if s.kind is kind)
        assert spec.legal == ("Art. 49",)

    @pytest.mark.parametrize("kind", [PAID, DEFERRED])
    def test_each_names_duty_among_what_explains_a_difference(self, kind):
        spec = next(s for s in CATALOGUE if s.kind is kind)
        assert any("duty" in sentence.lower() for sentence in spec.explains)

    def test_the_deferred_one_says_why_it_is_kept_apart(self):
        spec = next(s for s in CATALOGUE if s.kind is DEFERRED)
        assert "net a shortfall in one against an excess in the other" in spec.means

    @pytest.mark.parametrize("kind", [PAID, DEFERRED])
    def test_nothing_assumes_a_taxpayer_or_a_sector(self, kind):
        spec = next(s for s in CATALOGUE if s.kind is kind)
        prose = " ".join((spec.why, spec.means, spec.next_step, *spec.explains)).lower()
        for word in ("school", "hospital", "retail", "restaurant", "acme"):
            assert word not in prose


class TestTheGraphIsTheShapeTheyMake:
    """Two comparisons sharing both endpoints are a fork, not a triangle.

    The reconciliation tab drew closed loops of three sources and nothing else,
    so a pair like this had no picture at all. Drawn as two unrelated two-way
    comparisons it loses the property that makes it worth reading: the parts
    add to a fixed whole, so a shortfall on one box beside an excess on the
    other is one movement of value between them rather than two differences.
    """

    HELD = {DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}

    @staticmethod
    def stored(paid: str, deferred: str):
        return {
            PAID: Stored(PAID, ReconciliationStatus.UNEXPLAINED, Decimal(paid)),
            DEFERRED: Stored(DEFERRED, ReconciliationStatus.UNEXPLAINED, Decimal(deferred)),
        }

    def fork(self, paid: str, deferred: str, held=None):
        found = splits_for(
            ReconciliationSide.BORDER,
            self.HELD if held is None else held,
            self.stored(paid, deferred),
        )
        assert len(found) == 1
        return found[0]

    def test_it_is_drawn_from_one_source_to_another_with_a_part_on_each_edge(self):
        fork = self.fork("0.00", "0.00")
        assert fork.whole.key is SourceKey.CUSTOMS_IMPORT
        assert fork.counterpart.key is SourceKey.RETURN
        assert [name for name, _ in fork.parts] == [
            "VAT paid at the border",
            "VAT deferred to the return",
        ]

    def test_every_edge_names_a_comparison_the_catalogue_declares(self):
        """An edge with nothing behind it is a line drawn to fill a picture."""
        declared = {spec.kind for spec in CATALOGUE}
        assert all(leg.kind in declared for leg in self.fork("0.00", "0.00").legs)

    def test_opposite_directions_read_as_value_in_the_wrong_box(self):
        reading = self.fork("10000.00", "-10000.00").reading()
        assert "opposite directions" in reading
        assert "wrong regime" in reading

    def test_the_same_direction_reads_as_the_whole_population(self):
        reading = self.fork("5000.00", "3000.00").reading()
        assert "same direction" in reading

    def test_agreement_reads_as_agreement(self):
        assert "agrees" in self.fork("0.00", "0.00").reading()

    def test_a_part_that_agrees_has_no_direction(self):
        """It was read as differing "in the same direction" as the part that
        did, which said the whole population was out over a single part."""
        reading = self.fork("0.00", "-540847.53").reading()
        assert reading.startswith("Only one part differs - VAT deferred to the return.")
        assert "same direction" not in reading

    def test_the_deferred_part_draws_on_what_replaced_it(self):
        """Where the box against both of its sources replaced the deferred
        comparison, that is the deferred part's measure, and the comparison it
        replaced has no figure of its own to draw."""
        box = ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES
        fork = splits_for(
            ReconciliationSide.BORDER,
            self.HELD,
            {
                PAID: Stored(PAID, ReconciliationStatus.MATCHED, Decimal("0.00")),
                DEFERRED: Stored(DEFERRED, ReconciliationStatus.NOT_RUN, None, blocked_by="Replaced"),
                box: Stored(box, ReconciliationStatus.UNEXPLAINED, Decimal("-540847.53")),
            },
        )[0]
        deferred = dict(fork.parts)["VAT deferred to the return"]
        assert deferred.kind is box
        assert deferred.difference == Decimal("-540847.53")

    def test_a_part_that_could_not_be_drawn_stops_the_parts_being_read_together(self):
        """Two residuals only offset if both of them exist."""
        fork = splits_for(
            ReconciliationSide.BORDER,
            self.HELD,
            {PAID: Stored(PAID, ReconciliationStatus.UNEXPLAINED, Decimal("10000.00"))},
        )[0]
        assert "cannot be read against each other" in fork.reading()

    def test_nothing_here_adds_the_parts_up(self):
        """The residuals are the round's. Whether they offset is the auditor's
        reading of the picture, not a figure this layer produces."""
        fork = self.fork("10000.00", "-10000.00")
        assert [leg.difference for leg in fork.legs] == [Decimal("10000.00"), Decimal("-10000.00")]
        assert "sum" not in fork.reading().lower()

    def test_what_the_parts_add_to_is_said_once(self):
        assert "the whole import population" in self.fork("0.00", "0.00").sums_to

    def test_a_missing_document_drops_the_picture_rather_than_drawing_it_empty(self):
        """A fork whose every edge is dashed says only that a document is
        missing, which the list of what one more upload would open already
        says in counts."""
        assert splits_for(ReconciliationSide.BORDER, set(), self.stored("1.00", "1.00")) == []

    def test_a_side_that_divides_nothing_draws_no_fork(self):
        assert splits_for(ReconciliationSide.SALES, self.HELD, self.stored("1.00", "1.00")) == []
