"""What an imported line was, and the comparison that could never run without it.

Machinery, raw materials and goods for resale arrive through the same column of
the same file. They belong against three different parts of the ledger: capital
equipment should appear as an addition to fixed assets, raw materials should be
consumed into cost of sales or held, stock should be sold. The declaration does
not say which it is, and that is the fact `BOOKS_FIXED_ASSETS` needs.

So the catalogue gated it on `GOODS_CLASSIFIED`, and `recon_runner` returned
False for that on every case - "a semantic classification this platform does not
perform yet". The comparison has been declared, listed on the screen and never
once executed. This is that classification, asked the way every other semantic
question here is asked: the model proposes against the taxpayer's own declared
activity, an auditor confirms, and nothing is computed until they have.

The gate was right and stays. A comparison that put *all* imports against fixed
assets would report a manufacturer's entire raw-material spend as assets nobody
capitalised, which is why a keyword list over the descriptions was never the
answer either: "pump" is capital to the company that installs it and stock to
the company that sells it, and the same words justify both.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.accounts import AccountRole
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation import goods
from app.investigation.enums import DatasetKind, ReconciliationKind
from app.investigation.questions import GOODS_QUESTION_KEY
from app.rules.recon_bridges import books_fixed_assets
from app.rules.recon_catalogue import GOODS_CLASSIFIED, spec_for
from app.rules.recon_runner import _met, builder_for
from app.rules.registry import (
    CustomsLineView,
    CustomsView,
    LedgerAccountView,
    LedgerView,
    RuleContext,
)

D = Decimal


class Read:
    """A confirmed reading, in the shape `ctx.reading` returns one."""

    def __init__(self, engaged_under: str = "", unclear: bool = False):
        self.engaged_under = engaged_under
        self.is_unclear = unclear
        self.engages = bool(engaged_under)


def line(row: int, description: str, value: str) -> CustomsLineView:
    return CustomsLineView(
        row,
        row,
        f"D-{row}",
        None,
        date(2025, 11, 1),
        None,
        "Supplier",
        None,
        "CN",
        None,
        description,
        None,
        None,
        None,
        None,
        None,
        D(value),
        None,
        D("0.00"),
    )


def asset(row: int, code: str, name: str, period: tuple[str, str]) -> LedgerAccountView:
    return LedgerAccountView(
        row_id=row,
        row_number=row,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=D(period[0]),
        period_credit=D(period[1]),
        closing_debit=None,
        closing_credit=None,
        role=AccountRole.FIXED_ASSETS,
    )


def context(lines, accounts, readings: dict | None = None) -> RuleContext:
    return RuleContext(
        datasets={
            DatasetKind.CUSTOMS_IMPORT: CustomsView(
                dataset_id="imp", kind=DatasetKind.CUSTOMS_IMPORT, lines=lines
            ),
            DatasetKind.TRIAL_BALANCE: LedgerView(dataset_id="tb", accounts=accounts),
        },
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 10, 1),
        period_to=date(2025, 12, 31),
        receipt_readings={GOODS_QUESTION_KEY: readings or {}},
    )


def placed(**kinds: str) -> dict:
    """Confirmed readings, keyed the way a reading is keyed - by the wording."""
    from app.investigation.receipts import fingerprint

    return {fingerprint(wording): Read(kind) for wording, kind in kinds.items()}


ASSETS = [asset(2, "1600", "Plant and machinery", ("400000.00", "0.00"))]


class TestTheQuestionIsAskedOfTheImports:
    @pytest.mark.parametrize("number", ["24", "26"])
    def test_both_import_regimes_ask_it(self, number):
        from app.investigation import readings

        rule = next(r for r in readings.rules() if r.number == number)
        assert GOODS_QUESTION_KEY in [q.key for q in rule.questions]

    def test_it_is_a_question_of_its_own_and_not_a_label_on_another(self):
        """A forklift is capital and entirely deductible. Whether Article 50
        reaches a line and what the goods were are different questions of the
        same words, and one key answering both would answer one wrongly."""
        from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY

        assert GOODS_QUESTION_KEY != DEDUCTIBILITY_QUESTION_KEY

    def test_the_three_kinds_are_the_ones_the_precondition_names(self):
        assert goods.KINDS == ("CAPITAL_EQUIPMENT", "RAW_MATERIALS", "GOODS_FOR_RESALE")
        assert goods.GOODS_QUESTION.limb_keys == goods.KINDS

    def test_settling_it_is_not_a_finding(self):
        """Saying what goods were decides which comparison reads them. A
        difference in that comparison is where a question gets raised."""
        from app.investigation import readings
        from app.investigation.enums import GroupDecision

        rule = next(r for r in readings.rules() if r.number == "24")
        question = next(q for q in rule.questions if q.key == GOODS_QUESTION_KEY)
        assert GroupDecision.CONFIRM_FINDING not in question.decisions

    def test_the_screen_can_resolve_it_to_its_criteria(self):
        """The route maps a key to what it asks. A key with no criteria behind
        it is a question on the screen that cannot be put - and one resolved
        to another question's criteria is worse, because it can be put."""
        import inspect

        from app.investigation import goods, readings
        from app.routers import investigation

        assert "criteria_for(" in inspect.getsource(investigation._asking)
        assert readings.fixed_criteria(GOODS_QUESTION_KEY) is goods.GOODS_QUESTION


class TestThePreconditionCanNowBeMet:
    #: Which comparison the condition is being evaluated for. ``_met`` takes the
    #: spec because one condition reads it - the roles a comparison waits on are
    #: the roles that comparison sums - and this one does not, so any spec that
    #: declares the condition will do. The one that actually declares it, so the
    #: call is the call the runner makes.
    SPEC = spec_for(ReconciliationKind.BOOKS_INVENTORY_VS_SALES)

    def test_nothing_classified_is_still_not_met(self):
        assert _met(context([], ASSETS), self.SPEC, GOODS_CLASSIFIED) is False

    def test_one_confirmed_reading_meets_it(self):
        ctx = context([], ASSETS, placed(**{"steel coil": goods.RAW_MATERIALS}))

        assert _met(ctx, self.SPEC, GOODS_CLASSIFIED) is True

    def test_the_comparison_it_gates_now_has_a_builder(self):
        """It was declared, listed and unrunnable: PARTIAL with no builder,
        behind a precondition that returned False on every case."""
        assert builder_for(ReconciliationKind.BOOKS_FIXED_ASSETS) is not None
        assert spec_for(ReconciliationKind.BOOKS_FIXED_ASSETS).availability.value == "READY"

    def test_the_gate_itself_stays(self):
        """Still gated, and that is the point. Without the classification this
        comparison would put a manufacturer's raw materials against its fixed
        assets and report the whole spend as unrecorded."""
        assert GOODS_CLASSIFIED in spec_for(ReconciliationKind.BOOKS_FIXED_ASSETS).needs


class TestOnlyCapitalGoodsReachTheAssetComparison:
    LINES = [
        line(2, "CNC milling machine", "300000.00"),
        line(3, "steel coil", "500000.00"),
        line(4, "finished handsets for resale", "200000.00"),
    ]

    def test_raw_materials_and_stock_are_left_out(self):
        ctx = context(
            self.LINES,
            ASSETS,
            placed(
                **{
                    "CNC milling machine": goods.CAPITAL_EQUIPMENT,
                    "steel coil": goods.RAW_MATERIALS,
                    "finished handsets for resale": goods.GOODS_FOR_RESALE,
                }
            ),
        )
        bridge = books_fixed_assets(ctx)

        assert bridge is not None
        assert bridge.declared == D("300000.00"), "only the machine is capital equipment"

    def test_the_books_side_is_the_additions(self):
        ctx = context(self.LINES, ASSETS, placed(**{"CNC milling machine": goods.CAPITAL_EQUIPMENT}))

        assert books_fixed_assets(ctx).reconstructed == D("400000.00")

    def test_unclassified_value_is_named_rather_than_assumed(self):
        """Rule 2 on the face of the comparison: value nobody has placed is not
        capital and is not not-capital, and a difference read without knowing
        how much was never placed is read against a number that can still move."""
        ctx = context(self.LINES, ASSETS, placed(**{"CNC milling machine": goods.CAPITAL_EQUIPMENT}))
        bridge = books_fixed_assets(ctx)

        unplaced = [item for item in bridge.items if "not been settled" in item.label]
        assert len(unplaced) == 1
        assert abs(unplaced[0].amount) == D("700000.00"), "the coil and the handsets are unplaced"

    def test_everything_placed_leaves_nothing_unsettled(self):
        ctx = context(
            self.LINES,
            ASSETS,
            placed(
                **{
                    "CNC milling machine": goods.CAPITAL_EQUIPMENT,
                    "steel coil": goods.RAW_MATERIALS,
                    "finished handsets for resale": goods.GOODS_FOR_RESALE,
                }
            ),
        )

        assert not [i for i in books_fixed_assets(ctx).items if "not been settled" in i.label]

    def test_a_line_read_as_unclear_is_unplaced_not_excluded(self):
        readings = {**placed(**{"CNC milling machine": goods.CAPITAL_EQUIPMENT})}
        from app.investigation.receipts import fingerprint

        readings[fingerprint("steel coil")] = Read("", unclear=True)
        bridge = books_fixed_assets(context(self.LINES, ASSETS, readings))

        unplaced = [i for i in bridge.items if "not been settled" in i.label]
        assert unplaced and abs(unplaced[0].amount) == D("700000.00")

    def test_no_ledger_or_no_imports_builds_nothing(self):
        assert books_fixed_assets(context(self.LINES, [])) is None


class TestNothingIsComputedFromAnUnconfirmedReading:
    """The contract this check rests on, pinned at the point it is decided.

    It was a source assertion - that the orchestrator's reader contained the
    text ``held.confirmed`` - and it fired the moment that line learned a
    second answer, which is what a tripwire is for. The contract it was
    guarding is still true and is now conditional, so it is asserted here
    rather than read off the source:

        by default                      a proposal reaches no comparison, and a
                                        figure moves only on what an auditor
                                        settled
        on the auditor's own decision   the round proceeds on the proposals and
                                        records that it did, and *still* writes
                                        no confirmation - a confirmation is
                                        remembered for the taxpayer and reused
                                        on their later cases, so one nobody gave
                                        could never be told from a real one

    Running on a reading and agreeing with it are different acts. The first is
    a choice about this round; the second is a fact about the taxpayer.
    """

    def test_the_goods_question_is_one_of_the_ones_loaded(self):
        """Without it this comparison has nothing to read, and the gate it
        waited behind for its whole existence stays shut."""
        import inspect

        from app.investigation import orchestrator
        from app.investigation.questions import CONTEXT_QUESTION_KEYS, GOODS_QUESTION_KEY

        assert GOODS_QUESTION_KEY in CONTEXT_QUESTION_KEYS
        assert "CONTEXT_QUESTION_KEYS" in inspect.getsource(orchestrator._receipt_readings)

    def test_a_proposal_never_reaches_the_comparison_by_default(self):
        from app.ai.criteria import Label
        from app.investigation.receipts import Held, Reading

        held = Held(
            {
                "a": Reading(wording="a", key="a", label=Label.ENGAGES, reason="", confirmed=True),
                "b": Reading(wording="b", key="b", label=Label.ENGAGES, reason=""),
            }
        )

        assert set(held.taken(on_proposals=False)) == {"a"}

    def test_and_reaches_it_only_where_the_auditor_said_to(self):
        from app.ai.criteria import Label
        from app.investigation.receipts import Held, Reading

        held = Held({"b": Reading(wording="b", key="b", label=Label.ENGAGES, reason="")})

        assert set(held.taken(on_proposals=True)) == {"b"}
        # Taken, and still nobody's agreement. Which is what lets a figure
        # summed from it say what it rested on.
        assert held.taken(on_proposals=True)["b"].confirmed is False
        assert held.confirmed == {}
