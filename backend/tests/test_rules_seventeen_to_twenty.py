"""The four trial balance rules, against the shapes a real trial balance takes.

There is no standard chart of accounts and there is no standard trial balance
export. One taxpayer's file carries six columns - opening, movement and closing,
each split into its debit and its credit side. Another carries three signed
columns. Another carries only the two balances and leaves the movement to be
inferred. Another writes the movement as one figure and the direction in a
column beside it, and another writes its headers in Arabic. The same six facts
arrive five different ways, and a rule that worked on the file we happened to be
shown is a rule that reports nothing on the next taxpayer.

So each of these four rules is tested on every shape, and what is asserted is
not that they all conclude. Two of them do, one of them cannot on three of the
shapes, and the fourth is not arithmetic at all:

**Rule 17** - total revenue, advances received and other income against the sales
the return declares. Netting is all it needs, and every shape can net, so it
concludes on all of them.

**Rule 19** - the net VAT account against the net the return declares. Also a
netting question, on either of its two bases, so it also concludes on all of
them.

**Rule 18** - the debit movements on receivables against sales including tax.
This one needs one side of the movement on its own, and three of the five shapes
cannot supply it: a receivable billed a million and collected a million moved by
nothing, and no netting of that pair recovers the million. The comparison
declines and names the column that would answer it, which is a question for the
taxpayer rather than a defect here. Reporting the net as the debits would invent
the figure, and reporting nothing without saying why would be the false pass.

**Rule 20** - whether gifts and samples are recorded. No arithmetic over a trial
balance finds those; the answer is in the account names. So it is a
classification group an auditor settles and can put to the taxpayer, and it is
tested as that rather than as a comparison it was never going to be.
"""

from decimal import Decimal

import pytest

import app.rules.recon_bridges  # noqa: F401  - registers the builders
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.domain.rule_schedule import row as schedule_row
from app.ingest.canonical import TRIAL_BALANCE_FIELDS
from app.investigation import classification, reading_groups
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_catalogue import Asks, spec_for
from app.rules.recon_runner import run
from app.rules.registry import LedgerAccountView, LedgerView

from .spec_fixtures import case, ledger, vat_return

D = Decimal

#: Which comparison answers which rule of the schedule. Asserted below against
#: the schedule's own text, so a rule renumbered or reworded upstream fails here
#: rather than quietly pointing at the wrong arithmetic.
ANSWERS = {
    "17": ReconciliationKind.BOOKS_REVENUE_VS_RETURN,
    "18": ReconciliationKind.BOOKS_RECEIVABLES,
    "19": ReconciliationKind.BOOKS_NET_VAT,
}

#: One taxpayer, one period, one set of facts. Sales of 1,050 bearing 157.50 of
#: output tax, of which 100 was taken before the supply; 50 of input tax; and a
#: receivable debited with the invoice total because that is what a receivable is
#: debited with. Every shape below states exactly these and nothing else.
FACTS = (
    ("4000", "Sales revenue", AccountRole.REVENUE_TRADING, "credit", D("900.00")),
    ("4200", "Other income", AccountRole.REVENUE_OTHER, "credit", D("50.00")),
    ("2300", "Customer advances", AccountRole.ADVANCES_RECEIVED, "credit", D("100.00")),
    ("1100", "Trade receivables", AccountRole.RECEIVABLES, "debit", D("1207.50")),
    ("2100", "Output VAT control", AccountRole.VAT_OUTPUT, "credit", D("157.50")),
    ("1300", "Input VAT control", AccountRole.VAT_INPUT, "debit", D("50.00")),
)

RETURN = vat_return(
    amounts={"standard_rated_sales": D("1050.00")},
    vats={"standard_rated_sales": D("157.50"), "net_vat_due": D("107.50")},
)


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


def _six_columns() -> list[LedgerAccountView]:
    """Opening, movement and closing, each split into its two sides.

    The fullest shape, and the only one that answers every one of these rules.
    """
    rows = []
    for code, name, role, side, amount in FACTS:
        sides = (
            {"period_debit": amount, "opening_debit": D("0.00"), "closing_debit": amount}
            if side == "debit"
            else {"period_credit": amount, "opening_credit": D("0.00"), "closing_credit": amount}
        )
        rows.append(_account(code, name, role, **sides))
    return rows


def _balances_only() -> list[LedgerAccountView]:
    """No movement columns at all. The movement is the difference of two balances."""
    rows = []
    for code, name, role, side, amount in FACTS:
        sides = (
            {"opening_debit": D("0.00"), "closing_debit": amount}
            if side == "debit"
            else {"opening_credit": D("0.00"), "closing_credit": amount}
        )
        rows.append(_account(code, name, role, **sides))
    return rows


def _net_movement() -> list[LedgerAccountView]:
    """One signed movement column: the taxpayer's own netting, debit less credit."""
    return [
        _account(code, name, role, period_net=amount if side == "debit" else -amount)
        for code, name, role, side, amount in FACTS
    ]


def _net_and_balances() -> list[LedgerAccountView]:
    """A signed movement column beside closing balances. A common export shape."""
    rows = []
    for code, name, role, side, amount in FACTS:
        sides = (
            {"period_net": amount, "opening_debit": D("0.00"), "closing_debit": amount}
            if side == "debit"
            else {"period_net": -amount, "opening_credit": D("0.00"), "closing_credit": amount}
        )
        rows.append(_account(code, name, role, **sides))
    return rows


#: Every shape, and whether it states one side of the movement on its own. That
#: last column is the whole of what separates rule 18's answer from its decline.
SHAPES = [
    pytest.param(_six_columns, True, id="six-columns"),
    pytest.param(_balances_only, False, id="balances-only"),
    pytest.param(_net_movement, False, id="one-signed-movement-column"),
    pytest.param(_net_and_balances, False, id="signed-movement-and-balances"),
]


def _result(shape, kind):
    results = run(case(returned=RETURN, books=LedgerView(dataset_id=None, accounts=shape())))
    return next(r for r in results if r.kind is kind)


class TestTheRuleEachComparisonAnswers:
    """Transcribed from the schedule, never inferred. A comparison pointed at
    the wrong rule is a finding citing a provision about something else."""

    def test_seventeen_is_revenue_advances_and_other_income_against_the_return(self):
        rule = schedule_row("17")
        assert "revenue" in rule.rule.lower()
        assert "advance" in rule.rule.lower()
        assert "other income" in rule.rule.lower()
        assert "VAT return" in rule.rule

    def test_eighteen_is_receivable_debits_against_sales_including_tax(self):
        rule = schedule_row("18")
        assert "debit movements" in rule.rule
        assert "receivable" in rule.rule.lower()
        assert "including VAT" in rule.rule

    def test_nineteen_is_the_net_vat_account_against_the_return(self):
        rule = schedule_row("19")
        assert "net VAT account" in rule.rule
        assert "output VAT - input VAT - adjustments" in rule.rule

    def test_twenty_asks_whether_gifts_and_samples_are_recorded(self):
        rule = schedule_row("20")
        assert "gifts and samples" in rule.rule.lower()
        assert "clarify" in rule.action.lower()


class TestRuleSeventeenConcludesOnEveryShape:
    """Netting is all it asks of the file, and every shape can net."""

    @pytest.mark.parametrize(("shape", "states_sides"), SHAPES)
    def test_it_concludes(self, shape, states_sides):
        found = _result(shape, ANSWERS["17"])
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.declared == D("1050.00")
        assert found.bridge.reconstructed == D("1050.00")

    @pytest.mark.parametrize(("shape", "states_sides"), SHAPES)
    def test_and_says_which_basis_the_figure_came_from(self, shape, states_sides):
        """Three shapes, three bases, and they are not equally strong evidence.
        An auditor reading a difference has to know which was available."""
        found = _result(shape, ANSWERS["17"])
        assert "the period's movement" in found.bridge.declared_source or (
            "opening and closing balances" in found.bridge.declared_source
        )

    def test_all_three_populations_are_on_the_books_side(self):
        """Revenue alone would read 950 against a return that declared 1,050 and
        report the advance as under-declared revenue - which is the taxpayer
        declaring it correctly at the tax point."""
        found = _result(_six_columns, ANSWERS["17"])
        source = found.bridge.declared_source
        assert "revenue account(s)" in source
        assert "other income" in source
        assert "advance account(s)" in source


class TestRuleNineteenConcludesOnEveryShape:
    """Also a netting question, so the same answer on every shape."""

    @pytest.mark.parametrize(("shape", "states_sides"), SHAPES)
    def test_it_concludes(self, shape, states_sides):
        """The return leads on this one and the books are reconstructed against
        it, which is the opposite way round from rule 17 - the sign is
        information here, and it is the return that states the direction."""
        found = _result(shape, ANSWERS["19"])
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.declared == D("107.50"), "the return's net"
        assert found.bridge.reconstructed == D("107.50"), "the books' net"
        assert "VAT return" in found.bridge.declared_source

    @pytest.mark.parametrize(("shape", "states_sides"), SHAPES)
    def test_it_says_it_assembled_the_net_rather_than_reading_one(self, shape, states_sides):
        """These charts keep no net VAT account, so the figure is the output
        control less the input control - the same number the books arrive at,
        assembled here. Which basis was used is said, because one is the
        taxpayer's own statement of the figure and the other is not."""
        found = _result(shape, ANSWERS["19"])
        source = found.bridge.reconstructed_source
        assert "no net VAT account" in source, "the stronger basis was absent"
        assert "output and 1 input control account(s) set against each other" in source

    @pytest.mark.parametrize(("shape", "states_sides"), SHAPES)
    def test_and_names_the_adjustments_it_had_none_of(self, shape, states_sides):
        """The rule's third term. A chart with no adjustment account confirmed
        and a chart whose adjustments are nil produce the same figure, and only
        the first is a reason to look again."""
        found = _result(shape, ANSWERS["19"])
        assert "no adjustment account confirmed" in found.bridge.reconstructed_source


class TestRuleNineteenAsksOnlyInTheAuthoritysFavour:
    """ "If the difference is in ZATCA's favor, ask the taxpayer for
    clarification." One direction, and the comparison asked both.

    A taxpayer whose own books carry less tax than their return declared has
    over-declared. They are out of pocket and the authority is not, and the
    platform was writing to them about it - the same defect already found and
    corrected on rules 22 and 23.

    The direction is read off the sign, and the sign means one thing on both
    sides of this comparison: positive is owed to the authority and negative is
    reclaimable, on the return and in the books alike. That is what makes a
    single direction correct across both regimes rather than only the payable
    one, and the refund cases below are here because that is the half a reader
    would reasonably doubt.
    """

    def _net(self, books: Decimal, returned: Decimal):
        """A chart keeping one net VAT account, against a return stating its net."""
        rows = [
            _account(
                "2100",
                "VAT control",
                AccountRole.VAT_PAYABLE,
                opening_credit=D("0.00"),
                closing_credit=books,
                period_credit=books,
                period_debit=D("0.00"),
            )
        ]
        ctx = case(returned=vat_return(vats={"net_vat_due": returned}), books=ledger(rows))
        return next(r for r in run(ctx) if r.kind is ReconciliationKind.BOOKS_NET_VAT)

    def test_the_schedule_names_the_direction(self):
        assert "in ZATCA's favor" in schedule_row("19").action

    def test_the_spec_asks_the_way_the_schedule_does(self):
        assert spec_for(ReconciliationKind.BOOKS_NET_VAT).asks is Asks.SECOND_ABOVE

    # ------------------------------------------------- a position owed to the authority
    def test_books_carrying_more_tax_than_the_return_declared_is_the_question(self):
        found = self._net(books=D("150000.00"), returned=D("100000.00"))
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == D("-50000.00")

    def test_and_the_return_carrying_more_than_the_books_is_not(self):
        """Over-declared. It costs the taxpayer, not the authority."""
        found = self._net(books=D("100000.00"), returned=D("150000.00"))
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.notes, "closed with no reason given"
        assert "in the authority's favour" in found.notes[0]

    # ----------------------------------------------------------- a refund position
    def test_a_refund_the_books_do_not_support_is_the_question(self):
        """The return claimed 100,000 back and the books carry only 60,000 of
        it. Both figures are negative and the question is the same one: the
        books say more is owed to the authority than the return declared."""
        found = self._net(books=D("-60000.00"), returned=D("-100000.00"))
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == D("-40000.00")

    def test_and_a_refund_the_taxpayer_under_claimed_is_not(self):
        """The books carry a larger refund than the return asked for. The
        taxpayer left money with the authority, which is not a question to put
        to them."""
        found = self._net(books=D("-100000.00"), returned=D("-60000.00"))
        assert found.status is ReconciliationStatus.EXPLAINED
        assert found.notes

    def test_agreement_is_still_agreement(self):
        found = self._net(books=D("100000.00"), returned=D("100000.00"))
        assert found.status is ReconciliationStatus.MATCHED

    def test_the_figures_survive_the_direction_being_closed(self):
        """Closed as ordinary rather than closed over, so an auditor who thinks
        the over-declaration is worth chasing can still see it."""
        found = self._net(books=D("100000.00"), returned=D("150000.00"))
        assert found.bridge.declared == D("150000.00")
        assert found.bridge.reconstructed == D("100000.00")


class TestRuleEighteenNeedsOneSideAndSaysSo:
    """The one rule of the four that a shape can withhold.

    "Debit movements" is not a netting question. A receivable rises by what was
    invoiced and falls by what was collected, and a file stating only the net
    says neither: billed a million and collected a million moved by nothing. No
    arithmetic recovers the million from that, so the honest answers are the
    comparison where the file states the two sides and a decline naming the
    column everywhere else.
    """

    def test_it_concludes_where_the_file_states_its_two_sides(self):
        found = _result(_six_columns, ANSWERS["18"])
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.declared == D("1207.50"), "the debits alone"

    def test_and_both_sides_are_gross(self):
        """A receivable is debited with the invoice total, so the return side is
        its sales plus the output tax on them. Net against gross would report
        the whole of the output tax as a difference on every clean case."""
        found = _result(_six_columns, ANSWERS["18"])
        assert found.bridge.reconstructed == D("1207.50")
        assert "with the output tax" in found.bridge.reconstructed_source

    @pytest.mark.parametrize(
        "shape",
        [
            pytest.param(_balances_only, id="balances-only"),
            pytest.param(_net_movement, id="one-signed-movement-column"),
            pytest.param(_net_and_balances, id="signed-movement-and-balances"),
        ],
    )
    def test_a_shape_that_states_only_the_net_declines(self, shape):
        found = _result(shape, ANSWERS["18"])
        assert found.status is ReconciliationStatus.NOT_COMPARABLE

    @pytest.mark.parametrize(
        "shape",
        [
            pytest.param(_balances_only, id="balances-only"),
            pytest.param(_net_movement, id="one-signed-movement-column"),
            pytest.param(_net_and_balances, id="signed-movement-and-balances"),
        ],
    )
    def test_and_the_decline_names_the_column_that_would_answer_it(self, shape):
        """Which makes it a question for the taxpayer rather than a dead end.
        A decline that said only "not comparable" would send an auditor looking
        for a defect here."""
        found = _result(shape, ANSWERS["18"])
        assert "debits and credits separately" in found.blocked.says

    @pytest.mark.parametrize(
        "shape",
        [
            pytest.param(_balances_only, id="balances-only"),
            pytest.param(_net_movement, id="one-signed-movement-column"),
        ],
    )
    def test_it_never_reports_the_net_as_the_debits(self, shape):
        """The failure this guards. The net movement on these accounts is also
        1,207.50, because nothing was collected in the period - so a fallback to
        the net would produce an answer that looks right on this fixture and is
        wrong the moment a customer pays."""
        found = _result(shape, ANSWERS["18"])
        assert found.bridge is None, "no figure is offered at all"


class TestRuleTwentyIsReadRatherThanComputed:
    """It asks whether gifts and samples are recorded, and no arithmetic over a
    trial balance answers that: the account names are the only place a trial
    balance ever says what is in an account. So it is a classification group an
    auditor settles, and the rule's action - ask the taxpayer to clarify their
    nature - is a decision available on that group."""

    def test_the_taxonomy_has_a_role_for_what_was_given_away(self):
        assert AccountRole.GIFTS_AND_SAMPLES in AccountRole

    def test_and_a_group_of_its_own_rather_than_folded_into_blocked_expenditure(self):
        """Two different arguments. A giveaway may be a supply the taxpayer has
        to account for output tax on; restricted expenditure is about a
        deduction on the input side. One heading over both would put them under
        one decision."""
        group = classification.grouping_for(classification.GIVEN_AWAY)
        assert group is not None
        assert group.roles == frozenset({AccountRole.GIFTS_AND_SAMPLES})
        assert classification.grouping_of(AccountRole.GIFTS_AND_SAMPLES) == classification.GIVEN_AWAY
        assert classification.grouping_of(AccountRole.EXPENSE_BLOCKED) != classification.GIVEN_AWAY

    def test_the_auditor_can_put_it_to_the_taxpayer(self):
        """The rule's own action. A group an auditor can settle and not act on
        would record the reading and lose the rule."""
        group = classification.grouping_for(classification.GIVEN_AWAY)
        assert reading_groups.decidable(group.kind)

    def test_and_it_promises_no_comparison_it_cannot_open(self):
        """Honest about what it is. A group claiming to unlock arithmetic would
        have an auditor settle it and wait for a figure that never comes."""
        group = classification.grouping_for(classification.GIVEN_AWAY)
        assert group.opens == ()
        assert "no arithmetic over a trial balance will ever find them" in group.note


class TestTheFileCanArriveInAnyOfTheseShapes:
    """The parser's half of the same question. A rule that handles every shape
    is no use if the shapes do not survive being read off the sheet."""

    def test_the_six_column_form_is_named(self):
        bound = {field.name for field in TRIAL_BALANCE_FIELDS}
        assert {
            "opening_debit",
            "opening_credit",
            "period_debit",
            "period_credit",
            "closing_debit",
            "closing_credit",
        } <= bound

    def test_and_so_is_the_signed_form(self):
        bound = {field.name for field in TRIAL_BALANCE_FIELDS}
        assert {"opening_balance", "period_movement", "closing_balance"} <= bound

    def test_and_the_movement_with_a_direction_column_beside_it(self):
        """Some systems write one magnitude and a Dr/Cr indicator. Without the
        indicator the magnitude has no side, which is a different fact from a
        signed figure."""
        bound = {field.name for field in TRIAL_BALANCE_FIELDS}
        assert "movement_direction" in bound

    def test_the_signed_form_knows_it_is_redundant_beside_the_split_one(self):
        """A file carrying both must not have its movement counted twice. The
        pair is the stronger statement, so the single column stands down."""
        movement = next(f for f in TRIAL_BALANCE_FIELDS if f.name == "period_movement")
        assert set(movement.moot_when) == {"period_debit", "period_credit"}

    @pytest.mark.parametrize(
        ("name", "arabic"),
        [
            ("period_debit", "مدين"),
            ("period_credit", "دائن"),
            ("closing_balance", "الرصيد"),
            ("account_name", "اسم الحساب"),
        ],
    )
    def test_the_headers_can_be_arabic(self, name, arabic):
        """A register of Arabic headers is the ordinary case here, not an edge
        one, and a vocabulary of English only reads nothing off it."""
        field = next(f for f in TRIAL_BALANCE_FIELDS if f.name == name)
        assert arabic in field.aliases

    def test_the_schema_is_the_trial_balance_schema(self):
        from app.ingest.canonical import schema_for

        assert schema_for(DocumentKind.TRIAL_BALANCE) is TRIAL_BALANCE_FIELDS
