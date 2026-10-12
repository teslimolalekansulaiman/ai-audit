"""What case 7's reconciliation screen said about itself, made true.

Three things the screen said that its own figures contradicted.

    the purchases side      headed "Reconciles" twice - once as the question,
                            once as the figure - above two reverse-charge
                            residuals the sentence beside it named
    the border              "none of the comparisons drawn on this side leaves a
                            residual" and "Reconciles", over a picture of the
                            import regimes showing -540,847.53 in red: the
                            deferred goods, measured against box 9 on the
                            purchases side, with nothing saying so
    import declarations     the purchase register under "Declared", the
    against purchases       declarations under "Reconstructed" - and which of
                            the two stands on which side depends on whether
                            the declarations could be matched, so the names
                            are the builder's to state and the round's to keep
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.investigation import schemas as S
from app.investigation.enums import (
    DatasetKind,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
)
from app.investigation.models import InvestigationRound, Reconciliation
from app.investigation.reconciliation import persist_bridges
from app.investigation.service import open_on_side
from app.investigation.shapes import Stored, measured_elsewhere, splits_for
from app.rules.recon_runner import builder_for, run

from .spec_fixtures import case, declaration, row
from .test_everything_that_belongs_in_box_nine import _box, _deferred, _service

D = Decimal
PAID = ReconciliationKind.IMPORTS_PAID_VS_RETURN
DEFERRED = ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN
BOX = ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES
HELD = {DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}


class _Session:
    """Enough of a session for :func:`persist_bridges` to write into."""

    def __init__(self):
        self.added = []

    def add(self, record):
        self.added.append(record)

    async def flush(self):
        for record in self.added:
            if getattr(record, "id", None) is None:
                record.id = uuid.uuid4()


class TestEachFigureIsNamedForItsDocument:
    def test_unmatched_declarations_stand_against_the_purchase_register(self):
        bridge = builder_for(ReconciliationKind.IMPORTS_VS_PURCHASES)(
            case(purchases=[row()], declarations=[declaration()])
        )
        assert bridge.sides == ("Purchase register", "Import declarations")
        assert bridge.declared_source.startswith("Purchase register")

    async def test_the_round_keeps_the_names_it_was_given(self):
        session = _Session()
        ctx = case(purchases=[row()], declarations=[declaration()])
        await persist_bridges(session, InvestigationRound(id=uuid.uuid4()), run(ctx))
        stored = {r.kind: r for r in session.added if isinstance(r, Reconciliation)}

        assert stored[ReconciliationKind.IMPORTS_VS_PURCHASES].sides == [
            "Purchase register",
            "Import declarations",
        ]
        # A comparison whose figures are a declaration and a reconstruction
        # keeps the plain headings.
        assert stored[ReconciliationKind.PURCHASE].sides == []

    async def test_where_the_builder_says_nothing_the_catalogue_names_them(self):
        session = _Session()
        ctx = case(purchases=[row()])
        await persist_bridges(session, InvestigationRound(id=uuid.uuid4()), run(ctx))
        stored = {r.kind: r for r in session.added if isinstance(r, Reconciliation)}
        assert stored[ReconciliationKind.OUT_OF_PERIOD_PURCHASES].sides == ["Purchase register", "VAT return"]


class TestTheBorderSaysWhereItsDeferredGoodsAreMeasured:
    def fork(self):
        [found] = splits_for(
            ReconciliationSide.BORDER,
            HELD,
            {
                PAID: Stored(PAID, ReconciliationStatus.MATCHED, D("0.00")),
                DEFERRED: Stored(DEFERRED, ReconciliationStatus.NOT_RUN, None, blocked_by="Replaced"),
                BOX: Stored(BOX, ReconciliationStatus.UNEXPLAINED, D("-540847.53")),
            },
        )
        return found

    def test_the_picture_names_the_comparison_that_measures_the_part(self):
        reading = self.fork().reading()
        assert "measured on the purchases side under “Reverse-charge box against all its sources”" in reading

    def test_the_side_counts_it_and_its_sentence_says_where(self):
        count, tail = open_on_side(ReconciliationSide.BORDER, [], [self.fork()])
        assert count == 1
        assert "VAT deferred to the return" in tail
        assert "purchases side" in tail

    def test_a_part_measured_on_its_own_side_points_nowhere_else(self):
        [found] = splits_for(
            ReconciliationSide.BORDER,
            HELD,
            {
                PAID: Stored(PAID, ReconciliationStatus.MATCHED, D("0.00")),
                DEFERRED: Stored(DEFERRED, ReconciliationStatus.UNEXPLAINED, D("-540847.53")),
            },
        )
        deferred = dict(found.parts)["VAT deferred to the return"]
        assert measured_elsewhere(ReconciliationSide.BORDER, deferred) == ""
        assert open_on_side(ReconciliationSide.BORDER, [], [found]) == (0, "")


def _entry(kind, status, unexplained, note=""):
    return S.ReconciliationOut(
        kind=kind,
        label="",
        declared=None,
        reconstructed=None,
        unexplained=D(unexplained) if unexplained is not None else None,
        declared_source="",
        reconstructed_source="",
        items=[],
        status=status,
        note=note,
    )


class TestASideCountsWhatItLeavesOpen:
    def test_its_own_residuals(self):
        """Case 7's purchases: the headline pair agrees, box 9's two comparisons do not."""
        entries = [
            _entry(ReconciliationKind.PURCHASE, ReconciliationStatus.MATCHED, "0.00"),
            _entry(ReconciliationKind.INPUT_VAT, ReconciliationStatus.MATCHED, "0.00"),
            _entry(BOX, ReconciliationStatus.UNEXPLAINED, "-540847.53"),
            _entry(
                ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN,
                ReconciliationStatus.UNEXPLAINED,
                "-124158.38",
            ),
        ]
        assert open_on_side(ReconciliationSide.PURCHASES, entries, [])[0] == 2

    def test_a_difference_that_is_not_a_question_is_not_one_to_account_for(self):
        entries = [
            _entry(
                ReconciliationKind.IMPORTS_VS_PURCHASES,
                ReconciliationStatus.EXPLAINED,
                "184843986.74",
                note="A purchase register above the declarations holds what was bought at home as well.",
            )
        ]
        assert open_on_side(ReconciliationSide.BORDER, entries, [])[0] == 0

    def test_the_box_nine_case_end_to_end(self):
        """The whole round on case 7's figures, read the way the screen reads it."""
        results = {
            r.kind: r
            for r in run(case(returned=_box(), reverse_charge=[_service()], declarations=[_deferred()]))
        }
        assert results[BOX].bridge.unexplained == D("-540847.53")
