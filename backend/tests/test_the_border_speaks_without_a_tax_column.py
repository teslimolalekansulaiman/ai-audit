"""A return declaring no imports, beside a customs system holding declarations.

The two import regimes are told apart by whether the border collected tax on
each declaration. A customs extract need not carry that column - the one that
prompted this names the importer, the declaration numbers, the destination, the
goods, the two weights and the value assessed, and no tax at all. Both regime
comparisons then decline, each correctly, because neither can say which of the
two boxes a declaration belongs in.

What they decline to say is that goods crossed the border at all. The taxpayer
declared nothing under either import box; the customs system held ten
declarations against its own name, worth more than eight hundred thousand. The
triangle's third edge - the one between the return and customs - went undrawn
and explained itself as "one side of this comparison is not stated", over a
return that stated both boxes, as nil. A stated nil is a declaration, and the
engine says so itself everywhere else: a box left blank and a box stating
nothing are different claims.

That is the half of working rule 2 that fails in the direction that looks
careful - a check that could have tested something and chose not to. So the
comparison degrades: tax where the register states tax, and the value assessed
against both boxes together where it does not, saying which basis it used.
"""

from __future__ import annotations

from decimal import Decimal as D

from app.investigation.enums import (
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from app.investigation.shapes import Stored, shapes_for
from app.rules.recon_bridges import (
    import_vat_vs_return,
    imports_deferred_vs_return,
    imports_paid_vs_return,
    imports_value_vs_return,
)

#: Values invented for the test. What matters is that they are large, that the
#: return declares nothing for them, and that no line states a tax figure.
VALUES = (D("38367.00"), D("195671.00"), D("122774.00"), D("268568.00"))
ASSESSED = sum(VALUES, D("0.00"))


def _imports(*, states_tax: bool, duty=None):
    from .spec_fixtures import declaration, import_register

    lines = [
        declaration(
            f"BAY-{i:04d}",
            customs_value=value,
            import_vat=(value * D("0.15") if states_tax else None),
            customs_duty=duty,
        )
        for i, value in enumerate(VALUES, start=1)
    ]
    return import_register(lines, missing=[] if states_tax else ["import_vat"])


def _return(*, paid=D("0.00"), deferred=D("0.00")):
    from .spec_fixtures import vat_return

    return vat_return(
        amounts={"imports_vat_at_customs": paid, "imports_reverse_charge": deferred},
        vats={"imports_vat_at_customs": D("0.00"), "imports_reverse_charge": D("0.00")},
    )


def _case(*, states_tax: bool, returned=None, duty=None):
    from .spec_fixtures import case

    return case(declarations=_imports(states_tax=states_tax, duty=duty), returned=returned or _return())


class TestTheComparisonIsDrawnWhereTheSplitCannotBe:
    def test_a_register_with_no_tax_column_still_reaches_the_return(self):
        bridge = imports_value_vs_return(_case(states_tax=False))

        assert bridge is not None
        assert bridge.declared == D("0.00")
        assert bridge.reconstructed == ASSESSED

    def test_and_the_difference_is_the_whole_population(self):
        """The finding: nothing declared, against everything that crossed."""
        bridge = imports_value_vs_return(_case(states_tax=False))

        assert bridge.unexplained == -ASSESSED

    def test_the_regime_comparisons_still_decline_as_they_should(self):
        """They are not what this replaces. Without the column they genuinely
        cannot say which box a declaration belongs in, and guessing would put
        the whole population against one box and report the other unsupported.
        """
        ctx = _case(states_tax=False)

        assert imports_paid_vs_return(ctx) is None
        assert imports_deferred_vs_return(ctx) is None

    def test_the_vat_comparison_has_nothing_to_compare(self):
        """Correctly - there is no tax in the extract to put against the box."""
        bridge = import_vat_vs_return(_case(states_tax=False))

        assert bridge is None or bridge.reconstructed is None

    def test_it_nets_the_two_boxes(self):
        """What the regime comparisons refuse to do, and why it is right here:
        with no column telling the regimes apart there are not two figures for
        one to hide behind the other."""
        returned = _return(paid=D("100000.00"), deferred=D("50000.00"))
        bridge = imports_value_vs_return(_case(states_tax=False, returned=returned))

        assert bridge.declared == D("150000.00")

    def test_duty_is_named_rather_than_summed_away(self):
        bridge = imports_value_vs_return(_case(states_tax=False, duty=D("1000.00")))

        assert bridge.items
        assert "Duty" in bridge.items[0].label

    def test_the_source_says_the_two_boxes_could_not_be_told_apart(self):
        bridge = imports_value_vs_return(_case(states_tax=False))

        assert "cannot be told apart" in bridge.declared_source


class TestItStandsDownWhereItIsNotNeeded:
    def test_a_register_stating_tax_leaves_this_undrawn(self):
        """The regime comparisons say this and more. Drawing both would report
        the same difference twice."""
        ctx = _case(states_tax=True)

        assert imports_value_vs_return(ctx) is None
        assert imports_paid_vs_return(ctx) is not None

    def test_a_return_stating_neither_box_leaves_it_undrawn(self):
        """Working rule 2 in the other direction. A return that left both boxes
        blank has not declared nothing, and reading a blank as a nil would
        manufacture the whole population as a difference."""
        from .spec_fixtures import vat_return

        blank = vat_return(amounts={"imports_vat_at_customs": None, "imports_reverse_charge": None})

        assert imports_value_vs_return(_case(states_tax=False, returned=blank)) is None

    def test_one_box_stated_and_one_blank_is_still_compared(self):
        """Declining there would be the half of rule 2 that looks careful: the
        return has said something about its imports and it can be tested."""
        returned = _return(paid=D("0.00"), deferred=None)
        bridge = imports_value_vs_return(_case(states_tax=False, returned=returned))

        assert bridge is not None
        assert bridge.declared == D("0.00")


class TestTheTriangleEdgeDegradesRatherThanVanishing:
    HELD = {DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER, DatasetKind.CUSTOMS_IMPORT}

    def _edge(self, stored):
        drawn = shapes_for(ReconciliationSide.BORDER, self.HELD, stored)
        imports = next(shape for shape in drawn if shape.key == "BORDER_IMPORTS")
        return next(
            leg for leg in imports.legs if {leg.left.value, leg.right.value} == {"RETURN", "CUSTOMS_IMPORT"}
        )

    def _stored(self, **kinds):
        return {kind: Stored(kind, status, value) for kind, (status, value) in kinds.items()}

    def test_the_value_comparison_is_shown_where_the_tax_one_could_not_run(self):
        leg = self._edge(
            {
                ReconciliationKind.IMPORT_VAT_VS_RETURN: Stored(
                    ReconciliationKind.IMPORT_VAT_VS_RETURN,
                    ReconciliationStatus.NOT_RUN,
                    blocked_by="one side of this comparison is not stated",
                ),
                ReconciliationKind.IMPORTS_VALUE_VS_RETURN: Stored(
                    ReconciliationKind.IMPORTS_VALUE_VS_RETURN,
                    ReconciliationStatus.UNEXPLAINED,
                    -ASSESSED,
                ),
            }
        )

        assert leg.kind is ReconciliationKind.IMPORTS_VALUE_VS_RETURN
        assert leg.difference == -ASSESSED
        assert leg.drawn

    def test_the_tax_comparison_is_preferred_where_it_ran(self):
        leg = self._edge(
            {
                ReconciliationKind.IMPORT_VAT_VS_RETURN: Stored(
                    ReconciliationKind.IMPORT_VAT_VS_RETURN,
                    ReconciliationStatus.UNEXPLAINED,
                    D("-1500.00"),
                ),
                ReconciliationKind.IMPORTS_VALUE_VS_RETURN: Stored(
                    ReconciliationKind.IMPORTS_VALUE_VS_RETURN,
                    ReconciliationStatus.UNEXPLAINED,
                    -ASSESSED,
                ),
            }
        )

        assert leg.kind is ReconciliationKind.IMPORT_VAT_VS_RETURN

    def test_with_neither_drawn_it_explains_itself_as_the_preferred_one(self):
        """So the reason an auditor reads is the strongest comparison's, not
        whichever alternative happened to be listed last."""
        leg = self._edge(
            {
                # Another edge is drawn, so the triangle is worth showing. A
                # loop with nothing on it at all is dropped, which is its own
                # deliberate behaviour and not what this is about.
                ReconciliationKind.IMPORTS_VS_PURCHASES: Stored(
                    ReconciliationKind.IMPORTS_VS_PURCHASES,
                    ReconciliationStatus.UNEXPLAINED,
                    D("614456.57"),
                ),
                ReconciliationKind.IMPORT_VAT_VS_RETURN: Stored(
                    ReconciliationKind.IMPORT_VAT_VS_RETURN,
                    ReconciliationStatus.NOT_RUN,
                    blocked_by="one side of this comparison is not stated",
                ),
            }
        )

        assert leg.kind is ReconciliationKind.IMPORT_VAT_VS_RETURN
        assert not leg.drawn


class TestItIsRegisteredLikeEveryOtherComparison:
    def test_the_catalogue_describes_it(self):
        from app.rules.recon_catalogue import CATALOGUE

        spec = next(s for s in CATALOGUE if s.kind is ReconciliationKind.IMPORTS_VALUE_VS_RETURN)

        assert spec.title
        assert "which box a difference belongs in" in spec.means

    def test_it_measures_value_rather_than_tax(self):
        """The pairing on screen reads a base against the tax on it. A value
        comparison filed as a tax one would make the verdict say the rate was
        where the problem lay."""
        from app.investigation.service import _MEASURES

        assert _MEASURES[ReconciliationKind.IMPORTS_VALUE_VS_RETURN] == "base"

    def test_the_database_enum_carries_it(self):
        """It is a Postgres enum. A kind that exists only in Python raises the
        first time a round tries to store it, on a deployment and never here."""
        import pathlib

        migrations = pathlib.Path("alembic/versions").glob("*.py")
        declared = any("IMPORTS_VALUE_VS_RETURN" in path.read_text(encoding="utf8") for path in migrations)

        assert declared, "the kind is not added to the enum in any migration"
