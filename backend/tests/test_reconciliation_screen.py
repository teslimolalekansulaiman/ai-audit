"""What the reconciliation screen shows, and - the harder half - what it hides.

Twenty-two comparisons are declared and no case is ever all of them. The screen
has to decide what to draw, and the failure it is built against is not a wrong
number: it is twenty greyed-out rows that teach an auditor to stop reading, or a
comparison that quietly disappears because nobody could draw it.

So the rule is what is tested here. A comparison waiting on a document the case
does not hold never becomes a row - it is counted under the upload that would
buy it. Everything else keeps its place on the side it belongs to, including
the ones that could not be drawn, because silence about those is the false pass
the whole engine exists to refuse.

The shapes are tested for the same reason. An edge waiting on a document and an
edge held because the trial balance accounts are unclassified look identical on
a screen that draws them the same way, and the auditor's next move is opposite:
one is a letter to the taxpayer, the other is never.
"""

from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import schemas as S
from app.investigation.enums import (
    DatasetKind,
)
from app.investigation.enums import (
    ReconciliationKind as K,
)
from app.investigation.enums import (
    ReconciliationSide as Side,
)
from app.investigation.enums import (
    ReconciliationStatus as St,
)
from app.investigation.service import (
    _BRIDGE_LABELS,
    _CATALOGUE_ORDER,
    _MEASURES,
    _causes,
    _guidance,
    _headline,
    _on_a_side,
    _reading,
    _sides,
    _unlocks,
    _verdict,
)
from app.investigation.shapes import SHAPES, Stored, edge_kinds, shapes_for
from app.rules.recon_catalogue import Blocker, spec_for
from app.rules.triangle import SourceKey

from .spec_fixtures import case, ledger, row, vat_return

D = Decimal


def entry(
    kind: K,
    *,
    declared=None,
    reconstructed=None,
    explained="0",
    unexplained=None,
    status=St.UNEXPLAINED,
    blocked_by="",
) -> S.ReconciliationOut:
    """One stored comparison as the view receives it."""
    return S.ReconciliationOut(
        kind=kind,
        label=_BRIDGE_LABELS.get(kind, kind.value),
        declared=None if declared is None else D(declared),
        reconstructed=None if reconstructed is None else D(reconstructed),
        explained=D(explained),
        unexplained=None if unexplained is None else D(unexplained),
        declared_source="",
        reconstructed_source="",
        items=[],
        measures=_MEASURES.get(kind, ""),
        status=status,
        blocked_by=blocked_by,
    )


def drawn(kind: K, unexplained: str) -> S.ReconciliationOut:
    settled = abs(D(unexplained)) < 1
    return entry(
        kind,
        declared="1000",
        reconstructed="1000",
        unexplained=unexplained,
        status=St.MATCHED if settled else St.UNEXPLAINED,
    )


def held(kind: K, says: str) -> S.ReconciliationOut:
    return entry(kind, status=St.NOT_COMPARABLE, blocked_by=says)


class TestEveryComparisonCanBeShown:
    """The tables the screen reads are complete, or a comparison arrives as a
    bare identifier with no label, no unit and no meaning."""

    def test_every_kind_has_a_measure_and_a_label(self):
        gaps = [k.value for k in K if k not in _MEASURES or k not in _BRIDGE_LABELS]
        assert not gaps, gaps

    def test_no_two_comparisons_share_a_label(self):
        """The label is how a comparison is named in the unlock list and on its
        level, and two wearing the same one would have the auditor attaching a
        document to open something that was already on the screen."""
        labels = list(_BRIDGE_LABELS.values())
        assert len(labels) == len(set(labels))

    def test_every_measure_is_one_the_screen_knows_how_to_read(self):
        assert set(_MEASURES.values()) <= {"base", "tax", "movement"}

    def test_every_kind_has_a_place_in_the_reading_order(self):
        gaps = [k.value for k in K if k not in _CATALOGUE_ORDER]
        assert not gaps, gaps

    def test_a_level_label_is_shorter_than_the_catalogue_title(self):
        """The catalogue title names the edge of a triangle - two sources and
        the comparison between them. A level under a card is already inside
        that side, so it needs the noun and not the sentence."""
        for kind, label in _BRIDGE_LABELS.items():
            spec = spec_for(kind)
            if spec is not None:
                assert len(label) <= len(spec.title), kind

    def test_guidance_travels_with_the_figures(self):
        guidance = _guidance(K.INPUT_VAT)
        assert guidance.why and guidance.means
        assert guidance.explains
        assert guidance.legal


class TestWhatGetsARow:
    def test_a_side_with_no_entries_is_not_drawn_at_all(self):
        built = _sides([drawn(K.SALES, "0"), drawn(K.OUTPUT_VAT, "0")])
        assert [s.side for s in built] == [Side.SALES]

    def test_the_money_is_read_before_the_workings(self):
        built = _sides([drawn(K.SALES, "0"), drawn(K.NET_VAT, "500"), drawn(K.INPUT_VAT, "500")])
        assert [s.side for s in built] == [Side.OVERVIEW, Side.SALES, Side.PURCHASES]

    def test_levels_read_in_the_catalogue_order_not_the_storage_order(self):
        built = _sides([drawn(K.OUTPUT_VAT, "0"), drawn(K.CREDIT_NOTES_VS_SALES, "0"), drawn(K.SALES, "0")])
        assert [e.kind for e in built[0].entries] == [K.SALES, K.OUTPUT_VAT, K.CREDIT_NOTES_VS_SALES]

    def test_a_held_comparison_keeps_its_place_on_its_side(self):
        """Not exiled to a section of its own. What is in the way belongs
        beside the side it was going to say something about."""
        built = _sides([drawn(K.SALES, "0"), held(K.CREDIT_NOTES_VS_SALES, "not classified")])
        assert [e.kind for e in built[0].entries] == [K.SALES, K.CREDIT_NOTES_VS_SALES]

    def test_the_headline_is_the_sides_named_comparison(self):
        entries = [drawn(K.SALES, "9999"), drawn(K.OUTPUT_VAT, "-27000")]
        assert _headline(Side.SALES, entries) == D("-27000")

    def test_a_side_with_no_named_comparison_takes_its_largest_residual(self):
        """Cash has two comparisons and neither is "the tax one". A sum would
        be worse than either: a bank difference added to a purchase difference
        is not a quantity of anything."""
        entries = [drawn(K.BANK_RECEIPTS_VS_SALES, "400"), drawn(K.BANK_PAYMENTS_VS_PURCHASES, "-9000")]
        assert _headline(Side.CASH, entries) == D("-9000")

    def test_a_side_whose_comparisons_all_declined_has_no_headline(self):
        assert _headline(Side.BOOKS, [held(K.BOOKS_REVENUE, "unclassified")]) is None


class TestTheQuestionIsOnlyAskedWhereItCanBeAnswered:
    """The 2x2 is about how a consideration and the tax on it relate. Most of
    the new comparisons are one level only, and answering "rate question" from
    a single figure would be a verdict the figures do not support."""

    def test_a_pair_still_gets_its_question(self):
        verdict = _verdict(Side.PURCHASES, [drawn(K.PURCHASE, "0"), drawn(K.INPUT_VAT, "-27000")])
        assert verdict.question == "RATE"

    def test_a_tax_level_standing_alone_gets_no_question(self):
        verdict = _verdict(Side.BORDER, [drawn(K.IMPORT_VAT_VS_RETURN, "-5000")])
        assert verdict.question == ""

    def test_but_it_still_reports_the_difference_and_its_direction(self):
        """Silence about the figure would be worse than silence about the
        question: the amount is real and it is the reason to look."""
        verdict = _verdict(Side.BORDER, [drawn(K.IMPORT_VAT_VS_RETURN, "-5000")])
        assert verdict.tax_gap == D("-5000")
        assert verdict.direction == "UNDERSTATED"

    def test_a_side_with_no_tax_level_at_all_gets_no_question(self):
        verdict = _verdict(Side.CASH, [drawn(K.BANK_RECEIPTS_VS_SALES, "400")])
        assert verdict.question == ""


class TestASideThatIsNotAPairStillSaysSomething:
    def test_it_counts_what_was_drawn_and_what_was_left(self):
        reading = _reading(Side.BOOKS, [drawn(K.BOOKS_REVENUE, "240000"), drawn(K.BOOKS_OUTPUT_VAT, "0")])
        assert "1 of the 2" in reading

    def test_a_side_where_nothing_could_be_drawn_says_so_and_says_why(self):
        """The false pass this engine exists to refuse. A books card with no
        figures must never read as a books card with nothing wrong."""
        reading = _reading(Side.BOOKS, [held(K.BOOKS_REVENUE, "x"), held(K.BOOKS_OUTPUT_VAT, "x")])
        assert "None of the 2 comparisons on this side could be drawn" in reading
        assert "What holds each is stated below it" in reading

    def test_it_never_says_every_document_is_here_without_counting(self):
        """It opened "every document this side needs is attached ... no upload
        would clear it" above a picture whose missing sales register would have
        drawn two of its edges, and beside a list saying that register opens
        eight comparisons."""
        reading = _reading(Side.BOOKS, [held(K.BOOKS_REVENUE, "x"), held(K.BOOKS_OUTPUT_VAT, "x")], waiting=8)
        assert "8 more wait on a document this case does not hold" in reading
        assert "attached" not in reading
        assert "no upload" not in reading

    def test_a_difference_that_is_not_a_question_is_not_counted_as_a_residual(self):
        """A purchase register above the import declarations holds what was
        bought at home. "2 of the 4 comparisons leave a residual" counted it,
        and a second one like it, as differences to work."""
        ordinary = entry(
            K.IMPORTS_VS_PURCHASES,
            declared="185384834.27",
            reconstructed="540847.53",
            unexplained="184843986.74",
            status=St.EXPLAINED,
        )
        ordinary.note = "A purchase register above the declarations holds what was bought at home as well."
        reading = _reading(
            Side.BORDER, [drawn(K.IMPORT_VAT_VS_RETURN, "0"), ordinary, drawn(K.IMPORTS_PAID_VS_RETURN, "0")]
        )
        assert "None of the 3 comparisons drawn on this side leaves a residual to ask about" in reading
        assert "1 differs only in the direction that is not a question" in reading
        assert "leave a residual." not in reading

    def test_a_pair_that_agrees_still_names_the_rest_of_its_side(self):
        """ "The total and the VAT on it both agree with the return" stood above
        three comparisons on the same side that each left a residual."""
        reading = _reading(
            Side.PURCHASES,
            [
                drawn(K.PURCHASE, "0"),
                drawn(K.INPUT_VAT, "0"),
                drawn(K.OUT_OF_PERIOD_PURCHASES, "7246746.46"),
                drawn(K.REVERSE_CHARGE_BOX_VS_SOURCES, "-540847.53"),
            ],
        )
        assert "both agree" in reading
        assert "2 more comparisons on this side leave a residual" in reading
        assert _BRIDGE_LABELS[K.REVERSE_CHARGE_BOX_VS_SOURCES] in reading

    def test_both_kinds_of_undrawn_comparison_are_counted(self):
        """Counting only the held ones said "1 more could not be drawn" above
        two cards that had not been."""
        reading = _reading(
            Side.PURCHASES,
            [
                drawn(K.PURCHASE, "0"),
                drawn(K.INPUT_VAT, "0"),
                held(K.REVERSE_CHARGE_VS_RETURN, "x"),
                entry(K.EXEMPT_PURCHASES_VS_RETURN, status=St.NOT_RUN, blocked_by="box empty"),
            ],
        )
        assert "1 more could not be drawn" in reading
        assert "1 more had nothing on one side to compare against" in reading

    def test_a_card_declined_for_the_auditor_to_settle_is_counted_as_held(self):
        """A period card declining for a case period no document falls in is
        held for something the auditor settles, not short of a figure."""
        declined = entry(K.OUT_OF_PERIOD_PURCHASES, status=St.NOT_RUN, blocked_by="None of the documents")
        declined.blocker = Blocker.MAPPING.value
        reading = _reading(Side.PURCHASES, [drawn(K.PURCHASE, "0"), drawn(K.INPUT_VAT, "0"), declined])
        assert "1 more could not be drawn, for the reason stated on it" in reading
        assert "nothing on one side" not in reading

    def test_a_side_that_agrees_throughout_says_that_plainly(self):
        reading = _reading(
            Side.BORDER,
            [drawn(K.IMPORT_VAT_VS_RETURN, "0"), drawn(K.IMPORTS_VS_PURCHASES, "0")],
        )
        assert "within tolerance" in reading

    def test_held_comparisons_are_counted_beside_the_ones_that_ran(self):
        reading = _reading(
            Side.PURCHASES,
            [drawn(K.PURCHASE, "0"), drawn(K.INPUT_VAT, "-27000"), held(K.REVERSE_CHARGE_VS_RETURN, "x")],
        )
        assert "1 more could not be drawn" in reading


class TestWhatNeverReachesASide:
    def test_a_comparison_a_wider_one_replaced(self):
        replaced = entry(K.IMPORTS_DEFERRED_VS_RETURN, status=St.NOT_RUN, blocked_by="Not drawn on its own")
        replaced.blocker = Blocker.SUPERSEDED.value
        assert _on_a_side(replaced) is False

    def test_a_comparison_the_platform_has_no_builder_for(self):
        """Our backlog, not the taxpayer's file: on a case it read as a check
        that had been held, or asked for readings that would unlock nothing."""
        assert _on_a_side(held(K.REVERSE_CHARGE_VS_RETURN, "x")) is False
        assert _on_a_side(held(K.RESTRICTED_INPUT_VS_RETURN, "x")) is False
        assert _on_a_side(held(K.BANK_PAYMENTS_VS_PURCHASES, "x")) is False

    def test_everything_else_does_including_what_was_held(self):
        assert _on_a_side(held(K.BOOKS_REVENUE, "x")) is True
        assert _on_a_side(drawn(K.REVERSE_CHARGE_BOX_VS_SOURCES, "-540847.53")) is True


class TestWhatOneMoreDocumentOpens:
    def test_a_document_is_counted_with_the_comparisons_it_buys(self):
        found = _unlocks(
            {
                K.BOOKS_REVENUE: (DocumentKind.TRIAL_BALANCE,),
                K.BOOKS_OUTPUT_VAT: (DocumentKind.TRIAL_BALANCE,),
                K.IMPORT_VAT_VS_RETURN: (DocumentKind.CUSTOMS_IMPORT,),
            }
        )
        assert [(u.document, u.count) for u in found] == [
            (DocumentKind.TRIAL_BALANCE, 2),
            (DocumentKind.CUSTOMS_IMPORT, 1),
        ]

    def test_it_names_them_rather_than_only_counting_them(self):
        found = _unlocks({K.BOOKS_REVENUE: (DocumentKind.TRIAL_BALANCE,)})
        assert found[0].titles == [_BRIDGE_LABELS[K.BOOKS_REVENUE]]

    def test_a_comparison_waiting_on_two_documents_is_counted_under_both(self):
        """Attaching either one alone does not open it, and the auditor asking
        for one of them should see that it is not enough."""
        found = _unlocks(
            {K.IMPORTS_VS_PURCHASES: (DocumentKind.CUSTOMS_IMPORT, DocumentKind.PURCHASE_REGISTER)}
        )
        assert {u.document for u in found} == {
            DocumentKind.CUSTOMS_IMPORT,
            DocumentKind.PURCHASE_REGISTER,
        }

    def test_nothing_waiting_means_no_strip(self):
        assert _unlocks({}) == []


class TestWhySomethingWasHeld:
    def test_one_entry_per_cause_not_per_comparison(self):
        """Six identical rows hide whatever is not identical, and the auditor
        has one thing to do about all six."""
        ctx = case(returned=vat_return(), sales=[row()], books=ledger([]))
        found = _causes(
            ctx,
            [
                held(K.BOOKS_REVENUE, "x"),
                held(K.BOOKS_OUTPUT_VAT, "x"),
                held(K.BOOKS_INPUT_VAT, "x"),
            ],
        )
        assert len(found) == 1
        assert len(found[0].titles) == 3

    def test_a_mapping_is_the_auditors_to_clear_and_says_so(self):
        ctx = case(returned=vat_return(), sales=[row()], books=ledger([]))
        found = _causes(ctx, [held(K.BOOKS_REVENUE, "x")])
        assert found[0].blocker == Blocker.MAPPING.value
        assert found[0].clearable is True

    def test_a_missing_capability_is_never_the_auditors_to_clear(self):
        """And must never become a letter. A request sent because the engine is
        short of a feature arrives as a question nobody can answer."""
        ctx = case(returned=vat_return(), purchases=[row()])
        found = _causes(ctx, [held(K.REVERSE_CHARGE_VS_RETURN, "x")])
        assert found[0].blocker == Blocker.CAPABILITY.value
        assert found[0].clearable is False

    def test_what_the_auditor_can_clear_is_listed_first(self):
        ctx = case(returned=vat_return(), purchases=[row()], books=ledger([]))
        found = _causes(
            ctx,
            [
                held(K.REVERSE_CHARGE_VS_RETURN, "x"),
                held(K.BOOKS_REVENUE, "y"),
            ],
        )
        assert found[0].blocker == Blocker.MAPPING.value

    def test_a_comparison_that_ran_is_not_a_cause(self):
        ctx = case(returned=vat_return(), sales=[row()])
        assert _causes(ctx, [drawn(K.SALES, "0")]) == []


class TestTheShapesASideMakes:
    def test_every_edge_names_a_comparison_the_catalogue_declares(self):
        """An edge with no comparison behind it is a line drawn to make the
        picture look complete."""
        for shape in SHAPES:
            for _, _, kinds in shape.edges:
                # An edge may name one comparison or several, where a file may
                # not support the strongest. Every one of them still has to be
                # a comparison the catalogue describes.
                for kind in edge_kinds(kinds):
                    assert spec_for(kind) is not None, kind

    def test_every_edge_joins_two_of_the_shapes_own_points(self):
        for shape in SHAPES:
            for left, right, _ in shape.edges:
                assert left in shape.points and right in shape.points, shape.key

    def test_a_shape_is_closed_or_it_cannot_place_anything(self):
        """Three edges between three points. Two edges name a difference; only
        the third lets the odd one out be named."""
        for shape in SHAPES:
            assert len(shape.points) == 3
            pairs = {(min(left, right), max(left, right)) for left, right, _ in shape.edges}
            assert len(pairs) == 3

    def test_cash_draws_no_shape_because_nothing_closes_its_third_edge(self):
        """The bank speaks to recorded revenue and to the purchase register,
        and the catalogue joins those two to nothing. A triangle here would be
        a comparison the engine does not make."""
        assert shapes_for(Side.CASH, set(DatasetKind), {}) == []

    def test_the_net_position_draws_no_shape_either(self):
        assert shapes_for(Side.OVERVIEW, set(DatasetKind), {}) == []

    def test_the_border_makes_two_separate_pictures(self):
        """Imports and exports are separate loops, not one drawn twice. Each
        needs something of its own drawn on it to appear at all."""
        found = shapes_for(
            Side.BORDER,
            set(DatasetKind),
            {
                K.INPUT_VAT: Stored(K.INPUT_VAT, St.MATCHED, D("0")),
                K.SALES: Stored(K.SALES, St.MATCHED, D("0")),
            },
        )
        assert {shape.key for shape in found} == {"BORDER_IMPORTS", "BORDER_EXPORTS"}


class TestAnEdgeIsDrawnWaitingOrHeld:
    HELD = {DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER, DatasetKind.CUSTOMS_IMPORT}

    def _imports(self, stored):
        return next(s for s in shapes_for(Side.BORDER, self.HELD, stored) if s.key == "BORDER_IMPORTS")

    def _border(self, imports_vs_purchases: Stored):
        return self._imports(
            {
                K.INPUT_VAT: Stored(K.INPUT_VAT, St.MATCHED, D("-0.01")),
                K.IMPORTS_VS_PURCHASES: imports_vs_purchases,
                K.IMPORT_VAT_VS_RETURN: Stored(K.IMPORT_VAT_VS_RETURN, St.MATCHED, D("0")),
            }
        )

    def test_an_edge_differing_the_ordinary_way_is_not_a_question(self):
        """A purchase register above the import declarations holds what was
        bought at home. The triangle read that, beside two edges that agreed,
        as "all three sources differ from one another"."""
        shape = self._border(
            Stored(
                K.IMPORTS_VS_PURCHASES,
                St.EXPLAINED,
                D("184843986.74"),
                note="A purchase register above the declarations holds what was bought at home.",
            )
        )
        leg = next(x for x in shape.legs if x.kind is K.IMPORTS_VS_PURCHASES)
        assert leg.agrees is False and leg.question is False and not leg.differs
        assert shape.odd_one_out() is None
        reading = shape.reading()
        assert reading.startswith("No pair of the three differs in a way that is a question")
        assert "2 agree, and 1 differs only in the direction that is not one" in reading

    def test_one_pair_differing_is_one_question_not_three(self):
        shape = self._border(Stored(K.IMPORTS_VS_PURCHASES, St.UNEXPLAINED, D("-25000")))
        reading = shape.reading()
        assert reading.startswith(
            "One pair differs - import declarations against the purchases that record them"
        )
        assert "All three sources differ" not in reading

    def test_an_edge_takes_its_figure_from_the_round_and_never_computes_one(self):
        """One arithmetic, one answer. A picture that recomputed its own
        differences could disagree with the tiles beneath it, and an auditor
        would have no way to know which of the two to believe."""
        shape = self._imports(
            {
                K.IMPORT_VAT_VS_RETURN: Stored(K.IMPORT_VAT_VS_RETURN, St.UNEXPLAINED, D("-5000")),
            }
        )
        leg = next(x for x in shape.legs if x.kind is K.IMPORT_VAT_VS_RETURN)
        assert leg.difference == D("-5000")

    def test_a_missing_document_blocks_an_edge_and_says_which(self):
        """The dashed edge that says where the missing document would sit."""
        shape = next(
            s
            for s in shapes_for(
                Side.BORDER,
                {DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER},
                {K.INPUT_VAT: Stored(K.INPUT_VAT, St.UNEXPLAINED, D("-27000"))},
            )
            if s.key == "BORDER_IMPORTS"
        )
        leg = next(x for x in shape.legs if x.kind is K.IMPORTS_VS_PURCHASES)
        assert leg.blocked and not leg.held
        assert "import declarations" in leg.blocked

    def test_a_comparison_that_cannot_be_made_holds_the_edge_instead(self):
        """The state the old picture could not express. Both documents are
        here, so no upload changes anything - and an edge drawn as merely
        blocked would send the auditor after a file they already sent."""
        shape = self._imports(
            {
                K.IMPORTS_VS_PURCHASES: Stored(
                    K.IMPORTS_VS_PURCHASES, St.NOT_COMPARABLE, None, "unclassified"
                ),
            }
        )
        leg = next(x for x in shape.legs if x.kind is K.IMPORTS_VS_PURCHASES)
        assert leg.held == "unclassified"
        assert not leg.blocked
        assert leg.drawn is False

    def test_a_source_whose_every_edge_is_held_is_attached_and_unusable(self):
        """Not absent. The distinction is the auditor's next move."""
        says = "The trial balance accounts have not been classified."
        books = {DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER, DatasetKind.TRIAL_BALANCE}
        shape = shapes_for(
            Side.BOOKS,
            books,
            {
                K.SALES: Stored(K.SALES, St.MATCHED, D("0")),
                K.BOOKS_REVENUE: Stored(K.BOOKS_REVENUE, St.NOT_COMPARABLE, None, says),
                K.BOOKS_OUTPUT_VAT: Stored(K.BOOKS_OUTPUT_VAT, St.NOT_COMPARABLE, None, says),
            },
        )[0]
        ledger_point = next(p for p in shape.sources if p.key is SourceKey.LEDGER)
        assert ledger_point.unusable == says
        assert not ledger_point.absent
        assert "No document would change that" in shape.reading()

    def test_two_edges_disagreeing_at_one_point_names_it(self):
        """The conclusion three sources buy that two cannot."""
        shape = self._imports(
            {
                K.INPUT_VAT: Stored(K.INPUT_VAT, St.UNEXPLAINED, D("-27000")),
                K.IMPORTS_VS_PURCHASES: Stored(K.IMPORTS_VS_PURCHASES, St.UNEXPLAINED, D("3019109.04")),
                K.IMPORT_VAT_VS_RETURN: Stored(K.IMPORT_VAT_VS_RETURN, St.MATCHED, D("0")),
            }
        )
        assert shape.odd_one_out() is SourceKey.PURCHASE_REGISTER

    def test_an_open_edge_is_never_placed_on_an_incomplete_shape(self):
        """Two of three edges cannot break a tie, and naming a culprit from
        them would be the guess the third source exists to avoid."""
        shape = self._imports(
            {
                K.INPUT_VAT: Stored(K.INPUT_VAT, St.UNEXPLAINED, D("-27000")),
                K.IMPORTS_VS_PURCHASES: Stored(K.IMPORTS_VS_PURCHASES, St.NOT_COMPARABLE, None, "x"),
                K.IMPORT_VAT_VS_RETURN: Stored(K.IMPORT_VAT_VS_RETURN, St.MATCHED, D("0")),
            }
        )
        assert shape.odd_one_out() is None


class TestTheScreenAsTheApiServesIt:
    """The whole pipeline, on a real case with a real round behind it.

    None of this was covered before. The view assembles six sides, several
    shapes, the catalogue's prose and a live check of what is still missing,
    and every one of those could break without a single unit test noticing.
    """

    @pytest.fixture
    async def view(self, client, investigated):
        response = await client.get(f"/api/cases/{investigated}/investigation/reconciliation")
        assert response.status_code == 200, response.text
        return response.json()

    async def test_the_money_is_the_first_card(self, view):
        assert view["sides"][0]["side"] == "OVERVIEW"

    async def test_every_side_carries_its_shapes_as_a_list(self, view):
        """Singular was a limit, not a fact. The border makes two loops."""
        for side in view["sides"]:
            assert isinstance(side["triangles"], list)

    async def test_the_net_position_draws_no_shape(self, view):
        overview = next(s for s in view["sides"] if s["side"] == "OVERVIEW")
        assert overview["triangles"] == []

    async def test_a_drawn_level_carries_all_four_figures(self, view):
        """Explained among them. Without it a bridge that closed on a
        reconciling item reads as one that closed on its own."""
        levels = [e for side in view["sides"] for e in side["entries"] if e["unexplained"] is not None]
        assert levels
        for level in levels:
            assert level["explained"] is not None

    async def test_every_comparison_shown_carries_the_catalogue_reading(self, view):
        for side in view["sides"]:
            for entry in side["entries"]:
                assert entry["guidance"]["why"], entry["kind"]
                assert entry["guidance"]["means"], entry["kind"]

    async def test_a_comparison_waiting_on_an_upload_never_becomes_a_row(self, view):
        """The rule the whole screen turns on. This case holds the return and
        the two registers and nothing else, so the customs, books and bank
        comparisons are all waiting - and none of them may appear as a row."""
        shown = {e["kind"] for side in view["sides"] for e in side["entries"]}
        waiting = {title for unlock in view["unlocks"] for title in unlock["titles"]}
        assert waiting
        labels = {_BRIDGE_LABELS[K(kind)] for kind in shown}
        assert not (labels & waiting)

    async def test_it_says_which_upload_buys_what(self, view):
        assert view["unlocks"], "a case with three documents has something left to ask for"
        for unlock in view["unlocks"]:
            assert unlock["label"] and unlock["count"] == len(unlock["titles"])

    async def test_the_unlocks_are_ordered_by_what_they_buy(self, view):
        counts = [unlock["count"] for unlock in view["unlocks"]]
        assert counts == sorted(counts, reverse=True)

    async def test_nothing_shown_is_silently_empty(self, view):
        """A row with no figures must say why it has none. Silence there is the
        false pass the engine exists to refuse."""
        for side in view["sides"]:
            for entry in side["entries"]:
                if entry["unexplained"] is None:
                    assert entry["blocked_by"], entry["kind"]

    async def test_a_capability_that_is_missing_never_asks_the_taxpayer(self, view):
        """The guide is explicit. A request sent because the engine is short of
        an analysis arrives as a question nobody can answer."""
        for cause in view["causes"]:
            assert cause["blocker"] in {"MAPPING", "CAPABILITY"}
            if cause["blocker"] == "CAPABILITY":
                assert cause["clearable"] is False

    async def test_every_side_says_something_about_itself(self, view):
        for side in view["sides"]:
            assert side["reading"], side["side"]


class TestAnEmptyPictureIsNotDrawn:
    """A dashed point beside two solid edges earns its space: it says where the
    missing document would sit. Three dashed edges do not - the list of what one
    more upload opens already says that, in counts."""

    def test_a_loop_with_a_missing_apex_is_still_drawn(self):
        found = shapes_for(
            Side.BORDER,
            {DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER},
            {K.INPUT_VAT: Stored(K.INPUT_VAT, St.UNEXPLAINED, D("-27000"))},
        )
        assert [shape.key for shape in found] == ["BORDER_IMPORTS"]

    def test_a_loop_with_nothing_drawn_at_all_is_dropped(self):
        found = shapes_for(Side.BORDER, {DatasetKind.VAT_RETURN}, {})
        assert found == []

    def test_a_loop_held_rather_than_blocked_is_kept(self):
        """Held is a thing to say. It is also the only place the screen says
        it, so dropping the picture would drop the message."""
        books = {DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER, DatasetKind.TRIAL_BALANCE}
        found = shapes_for(
            Side.BOOKS,
            books,
            {
                K.SALES: Stored(K.SALES, St.NOT_RUN, None),
                K.BOOKS_REVENUE: Stored(K.BOOKS_REVENUE, St.NOT_COMPARABLE, None, "unclassified"),
                K.BOOKS_OUTPUT_VAT: Stored(K.BOOKS_OUTPUT_VAT, St.NOT_COMPARABLE, None, "unclassified"),
            },
        )
        assert len(found) == 1
