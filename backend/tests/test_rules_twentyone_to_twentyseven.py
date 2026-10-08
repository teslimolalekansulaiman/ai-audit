"""Rules 21 to 27, and the direction each of them actually asks in.

Five of these seven are arithmetic and two are readings. What the arithmetic
ones have in common is that most of them conclude in **one** direction only,
and the schedule says so in its action column: credit movements only where they
are *higher*, bank deposits only where they *exceed* declared sales, the import
value only where the *return* is higher. The other direction on each has an
ordinary explanation that is not evidence of anything, and reporting it as an
unexplained difference puts a property of ordinary trading in front of an
auditor as a question for the taxpayer.

``Asks`` exists for exactly that and was declared on two comparisons. Three more
needed it and said so in their own prose while the field said either way:
``BANK_RECEIPTS_VS_RETURN`` opened with "Only one direction concludes. Receipts
below declared sales is ordinary... and says nothing", and then the engine
reported it as UNEXPLAINED. ``IMPORTS_PAID_VS_RETURN`` named "the direction
worth asking about" and asked both. So the direction is declared now, and these
tests pin each one in both directions - because a comparison that asks the wrong
way is not a wrong number, it is a letter to a taxpayer about nothing.

Two needed a judgement before they could follow the schedule:

**Rule 25** asked either way, deliberately, on the argument that under deferral
the box does double duty - it is where the import is declared *and* where it is
deducted - so both directions cost the authority. The schedule's action column
says otherwise: it is rule 23's word for word, and asks only where the return is
higher. The argument also missed what else the box holds. Services received
from non-residents are declared in it under the reverse charge and never reach a
customs extract, so a return standing above the declarations because of them
was handed the only next step the comparison had, which was written for the
other direction. It follows the schedule now, and the services are named among
the explanations for the direction it asks.

**Rule 27** was the open one and is now settled: it follows the schedule, and
asks only where the return is higher. The catalogue had argued both directions
carry meaning, because customs above the box is goods that left the country and
appear in no export the taxpayer declared. That reading was not wrong about the
lead - goods reaching no declaration at all are a missing sale - but it was
wrong about where to chase it. A missing sale shows in the sales register, the
export register is already put against that register, and raising it here as
well would be the same cause on two comparisons, one of them against a document
that cannot answer it. The other direction also has ordinary causes that say
nothing about the return: an agent or the customer's own declaration, a shipment
and its invoice falling in different periods, customs value against commercial
value, and goods declared as standard-rated supplies rather than as exports.
"""

from decimal import Decimal

import pytest

import app.rules.recon_bridges  # noqa: F401  - registers the builders
from app.ai.criteria import Label
from app.domain.accounts import AccountRole
from app.domain.rule_schedule import row as schedule_row
from app.investigation import classification, readings
from app.investigation.enums import DatasetKind, ReconciliationKind, ReconciliationStatus
from app.investigation.goods import GOODS_QUESTION_KEY
from app.investigation.receipts import RECEIPT_QUESTION_KEY
from app.rules.recon_catalogue import Asks, spec_for
from app.rules.recon_runner import run
from app.rules.registry import LedgerAccountView, LedgerView

from .spec_fixtures import bank, bank_line, case, customs_register, declaration, row, vat_return
from .test_rule_twentytwo import read_as

D = Decimal

#: Which comparison answers which rule, and which way that rule asks. Both
#: halves are the point: a comparison pointed at the wrong rule cites the wrong
#: provision, and one pointed the wrong way writes to the taxpayer about the
#: direction their own trading explains.
ANSWERS = {
    "21": (ReconciliationKind.BOOKS_INVENTORY_VS_SALES, Asks.FIRST_ABOVE),
    "22": (ReconciliationKind.BANK_RECEIPTS_VS_RETURN, Asks.SECOND_ABOVE),
    "23": (ReconciliationKind.IMPORTS_PAID_VS_RETURN, Asks.FIRST_ABOVE),
    "25": (ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN, Asks.FIRST_ABOVE),
    "27": (ReconciliationKind.EXPORTS_VS_RETURN, Asks.FIRST_ABOVE),
}


def _account(code, name, role, **columns) -> LedgerAccountView:
    base = dict(
        row_id=None,
        row_number=1,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=None,
        period_credit=None,
        closing_debit=None,
        closing_credit=None,
        period_net=None,
        role=role,
    )
    return LedgerAccountView(**{**base, **columns})


def _found(ctx, kind):
    return next(r for r in run(ctx) if r.kind is kind)


# ----------------------------------------------------------------- the schedule
class TestEachRuleIsTheOneItSaysItIs:
    """Transcribed, never inferred, so a rule reworded upstream fails here."""

    def test_twentyone_is_inventory_credits_against_declared_sales(self):
        rule = schedule_row("21")
        assert "credit movements from inventory" in rule.rule
        assert "higher" in rule.action, "it asks in one direction"
        assert "excluding sales returns" in rule.action

    def test_twentytwo_is_bank_deposits_against_sales_including_vat(self):
        rule = schedule_row("22")
        assert "bank deposits" in rule.rule
        assert "inter-account transfers, owners' deposits, and financing" in rule.rule
        assert "exceed" in rule.action, "it asks in one direction"

    @pytest.mark.parametrize("number", ["23", "25"])
    def test_the_import_value_rules_compare_customs_with_what_was_deducted(self, number):
        rule = schedule_row(number)
        assert "total import value on which VAT was calculated at Customs" in rule.rule
        assert "deducted in the VAT return" in rule.rule

    def test_and_the_two_regimes_are_different_rules(self):
        """Which is why they are two comparisons. The tax moves differently
        through each, and one comparison against both boxes together would net a
        shortfall in one against an excess in the other."""
        assert "VAT paid at Customs" in schedule_row("23").document
        assert "VAT deferred at Customs" in schedule_row("25").document

    @pytest.mark.parametrize("number", ["24", "26"])
    def test_the_nature_rules_are_article_fifty_and_forty_nine(self, number):
        rule = schedule_row(number)
        assert "nature of imported purchases" in rule.rule
        assert "Article 50" in rule.articles
        assert "Article 49" in rule.articles

    def test_twentyseven_is_the_export_value_against_the_export_box(self):
        rule = schedule_row("27")
        assert "total export value" in rule.rule
        assert "export sales in the VAT return" in rule.rule


class TestTheDirectionIsDeclaredWhereTheRuleStatesOne:
    @pytest.mark.parametrize(("number", "kind", "asks"), [(n, *v) for n, v in ANSWERS.items()])
    def test_the_spec_says_which_way_it_asks(self, number, kind, asks):
        assert spec_for(kind).asks is asks

    @pytest.mark.parametrize(
        ("number", "kind"),
        [(n, v[0]) for n, v in ANSWERS.items() if v[1] is not Asks.EITHER_WAY],
    )
    def test_and_a_one_way_comparison_says_what_the_other_way_means(self, number, kind):
        """The note an auditor reads where the difference falls the ordinary
        way. Without it the screen says EXPLAINED and explains nothing, which
        reads as a comparison that gave up."""
        assert spec_for(kind).other_way, kind.value


# ------------------------------------------------- 21: stock against supplies
#: Stock released at cost against supplies declared at price. A business trading
#: at any margin declares more than the stock it released, so only the other
#: direction is a question.
STOCK = [
    _account("1400", "Inventory", AccountRole.INVENTORY, period_credit=D("800.00"), period_debit=D("0.00")),
    _account(
        "4000",
        "Sales revenue",
        AccountRole.REVENUE_TRADING,
        period_credit=D("1000.00"),
        period_debit=D("0.00"),
    ),
    _account(
        "4100", "Sales returns", AccountRole.REVENUE_CONTRA, period_debit=D("0.00"), period_credit=D("0.00")
    ),
]


def _stock_case(declared: str):
    return case(
        returned=vat_return(amounts={"standard_rated_sales": D(declared)}),
        books=LedgerView(dataset_id=None, accounts=STOCK),
        sales=[row()],
    )


class TestRuleTwentyOne:
    def test_stock_released_below_the_supplies_declared_is_not_a_question(self):
        """And it does better than declining to ask: it names the margin.

        Inventory is credited at what the goods cost and a supply is declared at
        what they sold for, so the gap in this direction *is* the margin. The
        bridge says so as an explanatory item with the percentage on it, which
        closes the comparison - so the direction note never has to be reached.
        A note saying "this direction is ordinary" tells an auditor less than a
        line saying the margin was 20%.
        """
        found = _found(_stock_case("1000.00"), ANSWERS["21"][0])
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.bridge.unexplained == D("0.00")
        assert any("Gross margin" in item.label for item in found.bridge.items)

    def test_and_the_direction_is_still_declared_for_where_the_margin_cannot_close_it(self):
        """The item closes the ordinary case on an ordinary margin. The
        declaration is what holds where it cannot - a loss-making period, or a
        margin the figures do not support - so the two are not redundant."""
        assert spec_for(ANSWERS["21"][0]).asks is Asks.FIRST_ABOVE

    def test_stock_released_above_them_is(self):
        """Goods left the warehouse that no declared supply accounts for."""
        found = _found(_stock_case("100.00"), ANSWERS["21"][0])
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_it_reads_the_sales_returns_the_rule_tells_it_to_exclude(self):
        """ "Excluding sales returns from the calculation" is the rule's own
        instruction, and the role it reads them from is confirmed rather than
        guessed from a name."""
        assert AccountRole.REVENUE_CONTRA in classification.roles_for(ANSWERS["21"][0])


# --------------------------------------------- 22: the bank against the return
def _bank_case(deposited: str, declared: str = "100000.00"):
    return case(
        returned=vat_return(amounts={"total_sales": D(declared)}, vats={"standard_rated_sales": D("0.00")}),
        statement=bank([bank_line(description="customer payment", deposit_amount=D(deposited))]),
        readings={RECEIPT_QUESTION_KEY: {r.key: r for r in [read_as("customer payment", Label.ENGAGES)]}},
    )


class TestRuleTwentyTwo:
    """The fix this file was written for.

    It used to ask either way, so a taxpayer whose customers pay on terms - who
    banks less in a period than they declare, which is every taxpayer with any
    terms at all - had the gap reported as an unexplained difference. The
    catalogue said "Receipts below declared sales is ordinary... and says
    nothing" in the same breath.
    """

    def test_deposits_below_declared_sales_is_not_a_question(self):
        found = _found(_bank_case("50000.00"), ANSWERS["22"][0])
        assert found.status is ReconciliationStatus.EXPLAINED
        assert "asks only where they exceed them" in found.notes[0]

    def test_deposits_above_declared_sales_is(self):
        """Money that reached the business and not the return."""
        found = _found(_bank_case("150000.00"), ANSWERS["22"][0])
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_and_the_residual_is_not_touched_by_the_direction(self):
        """Only the conclusion drawn from it changes. A direction that altered
        the figure would make the two cases incomparable."""
        below = _found(_bank_case("50000.00"), ANSWERS["22"][0])
        assert below.bridge.unexplained == D("50000.00")

    def test_an_unread_credit_side_still_declines_rather_than_concluding_either_way(self):
        """The direction is not a way past the confirm gate. A statement nobody
        has read is a population, not a figure."""
        found = _found(
            case(
                returned=vat_return(amounts={"total_sales": D("100000.00")}),
                statement=bank([bank_line(description="customer payment", deposit_amount=D("50000.00"))]),
            ),
            ANSWERS["22"][0],
        )
        assert found.status is ReconciliationStatus.NOT_COMPARABLE


# ------------------------------------------- 23 and 25: the two import regimes
def _imports_case(box: str, value: str, *, deferred: bool):
    return case(
        returned=vat_return(
            amounts={("imports_reverse_charge" if deferred else "imports_vat_at_customs"): D(box)}
        ),
        declarations=customs_register(
            [declaration("D-1", customs_value=D(value), import_vat=D("0.00") if deferred else D("1500.00"))]
        ),
    )


class TestRuleTwentyThree:
    """The border already collected the tax, so only one direction costs the
    authority."""

    def test_the_return_above_the_declarations_is_a_question(self):
        found = _found(_imports_case("12000.00", "10000.00", deferred=False), ANSWERS["23"][0])
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_the_declarations_above_the_return_is_not(self):
        """Imports that cleared and were not deducted cost the taxpayer the
        input tax rather than the authority the output tax."""
        found = _found(_imports_case("8000.00", "10000.00", deferred=False), ANSWERS["23"][0])
        assert found.status is ReconciliationStatus.EXPLAINED
        assert "costs the taxpayer" in found.notes[0] or "cost the taxpayer" in found.notes[0]


class TestRuleTwentyFive:
    """The direction the schedule states, which is rule 23's.

    The schedule's action for deferred imports is the paid regime's word for
    word: ask only where the return is higher.
    """

    def test_the_schedule_asks_where_the_return_is_higher(self):
        assert schedule_row("25").action == schedule_row("23").action
        assert "VAT return is higher" in schedule_row("25").action

    def test_the_return_above_the_declarations_is_a_question(self):
        found = _found(_imports_case("12000.00", "10000.00", deferred=True), ANSWERS["25"][0])
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_and_services_under_the_reverse_charge_are_named_as_its_ordinary_explanation(self):
        """The same box declares them and no customs extract carries one, so a
        return standing higher because of them is asked about, as the schedule
        says, with the reason it ordinarily is in front of the auditor."""
        spec = spec_for(ANSWERS["25"][0])
        assert any("non-residents" in reason for reason in spec.explains)
        assert "reverse-charge listing" in spec.next_step

    def test_the_declarations_above_the_return_is_not(self):
        found = _found(_imports_case("8000.00", "10000.00", deferred=True), ANSWERS["25"][0])
        assert found.status is ReconciliationStatus.EXPLAINED
        assert "only where the return is higher" in found.notes[0]

    def test_the_regimes_are_never_netted_against_each_other(self):
        """One comparison over both boxes would net a shortfall in one against
        an excess in the other and report a case that ties."""
        paid, deferred = ANSWERS["23"][0], ANSWERS["25"][0]
        assert paid is not deferred
        assert spec_for(paid).title != spec_for(deferred).title


class TestTheRegimeSplitSurvivesTheFileItCameIn:
    """Which regime a declaration belongs to is read off the VAT the border
    collected, and a file that does not state it must not be assigned one."""

    def test_a_register_with_no_vat_column_assigns_no_regime_at_all(self):
        """Every line would otherwise look like a deferral, putting the whole
        population against the wrong box and reporting the paid box as entirely
        unsupported - a confident finding drawn from a column the export
        happened not to include."""
        ctx = case(
            returned=vat_return(
                amounts={"imports_vat_at_customs": D("10000.00"), "imports_reverse_charge": D("4000.00")}
            ),
            declarations=customs_register(
                [declaration("X-1", customs_value=D("14000.00"), import_vat=None)],
                missing=("import_vat",),
            ),
        )
        for number in ("23", "25"):
            found = _found(ctx, ANSWERS[number][0])
            assert found.status is ReconciliationStatus.NOT_RUN
            assert found.bridge is None

    def test_a_line_stating_no_vat_is_counted_apart_from_both(self):
        """A blank is not a nil. Read as one it would move value into the
        deferred regime and report a deduction the taxpayer never claimed."""
        ctx = case(
            returned=vat_return(amounts={"imports_vat_at_customs": D("10000.00")}),
            declarations=customs_register(
                [
                    declaration("P-1", customs_value=D("10000.00"), import_vat=D("1500.00")),
                    declaration("U-1", customs_value=D("5000.00"), import_vat=None),
                ]
            ),
        )
        found = _found(ctx, ANSWERS["23"][0])
        assert found.bridge.reconstructed == D("10000.00"), "the unstated line is not in the paid regime"
        deferred = _found(ctx, ANSWERS["25"][0])
        assert deferred.bridge.reconstructed == D("0.00"), "nor in the deferred one"


# ----------------------------------------- 24 and 26: what the goods were for
class TestRulesTwentyFourAndTwentySix:
    """Not arithmetic. Whether an import relates to the business is a question
    about what the goods were, and the only place a declaration says that is its
    description - so both regimes put it to the auditor as a reading."""

    @pytest.mark.parametrize("number", ["24", "26"])
    def test_the_rule_is_on_the_readings_and_asks_what_the_goods_were(self, number):
        rule = next(r for r in readings.rules() if r.number == number)
        assert GOODS_QUESTION_KEY in [q.key for q in rule.questions]

    @pytest.mark.parametrize("number", ["24", "26"])
    def test_and_whether_article_fifty_reaches_the_line(self, number):
        """Two questions of the same declarations with different answers. A
        forklift is capital and fully deductible; whether Article 50 blocks a
        line and what the goods were are not the same question."""
        from app.investigation.deductibility import DEDUCTIBILITY_QUESTION_KEY

        rule = next(r for r in readings.rules() if r.number == number)
        assert DEDUCTIBILITY_QUESTION_KEY in [q.key for q in rule.questions]

    def test_each_regime_is_asked_of_its_own_population(self):
        """A reading agreed over the imports the border taxed says nothing about
        the ones it deferred, and one population for both would report a count
        neither regime has."""
        asked = {
            number: {
                q.population.key for q in next(r for r in readings.rules() if r.number == number).questions
            }
            for number in ("24", "26")
        }
        assert asked["24"] != asked["26"]
        assert asked["24"] and asked["26"]


# ------------------------------------------------------- 27: the way out
class TestRuleTwentySeven:
    """One direction, the schedule's: "if the amount reported in the VAT return
    is higher, ask about the difference."

    Customs above the box is goods that left the country and appear in no
    export the taxpayer declared, which is a real lead and the wrong comparison
    to chase it on - a missing sale shows in the sales register, which the
    export register is already put against. Here it is closed as ordinary, with
    the reason stated.
    """

    def _exports(self, box: str, value: str):
        return case(
            returned=vat_return(amounts={"exports": D(box)}),
            exports=customs_register(
                [declaration("E-1", customs_value=D(value), customs_duty=None, import_vat=None)],
                DatasetKind.CUSTOMS_EXPORT,
            ),
        )

    def test_the_box_above_the_declarations_is_a_question(self):
        """Zero rating claimed that no declaration supports."""
        found = _found(self._exports("9000.00", "7000.00"), ANSWERS["27"][0])
        assert found.status is ReconciliationStatus.UNEXPLAINED

    def test_and_the_other_way_round_is_not(self):
        """The direction the schedule's action does not ask for."""
        found = _found(self._exports("5000.00", "7000.00"), ANSWERS["27"][0])
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.notes, "closed with no reason given"

    def test_the_figures_survive_the_direction_being_closed(self):
        """Closed as ordinary rather than closed over, so an auditor who thinks
        the schedule is wrong here can see what it decided not to ask about."""
        found = _found(self._exports("5000.00", "7000.00"), ANSWERS["27"][0])
        assert found.bridge.declared == D("5000.00")
        assert found.bridge.reconstructed == D("7000.00")

    def test_it_closes_on_nothing_it_cannot_measure(self):
        """No explanatory item for the exported services the box also holds.
        One carrying the whole residual would close the bridge and report a
        match, turning the question into a clean screen."""
        found = _found(self._exports("9000.00", "7000.00"), ANSWERS["27"][0])
        assert found.bridge.items == []
