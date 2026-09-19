"""The largest supplier is the largest one, whichever way the file is written.

A concentration answers how much of a file sits with how few names. An auditor
sampling ten declarations out of four hundred reads it to find the ten that
carry the money, so a wrong answer sends the whole sample at the wrong rows.

On a purchase register of 78 lines, every one of them written on the credit
side, the screen said:

    PR-CON-001   Largest supplier is 0.0% of value.
                 largest AT   largest_value -52.17   share 0.01%

AT is one line of gift bags. The largest supplier on that file carried SAR
151,680.00 - 26.5% of it - for warehouse works, a guard room and classroom
vinyl. Ranking by signed total had returned the least negative supplier, which
on an all-negative file is the smallest one, and the check reported it without
a word.

It is not a property of negative files. Any register mixing charges with
reversals ranks wrong by signed total, and netting the two off for the
denominator returns shares above 100% or below zero. So the ordering and the
denominator both take the size of what each name moved, three rules share one
ranking rather than three copies of it, and the totals keep the signs the
taxpayer wrote: a file that does not settle what its negatives are does not get
that settled by a ranking either - it gets told what was ranked.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import concentrated, get_rule

from .spec_fixtures import bank_line, case, customs_register, declaration, row

#: The four largest suppliers on the register that exposed this, carrying the
#: names the file used and the values it stated. Four rather than forty-four:
#: the defect needs no more, and the arithmetic stays checkable by hand.
REAL = (
    ("R", "-151680.00"),
    ("M", "-113792.85"),
    ("G", "-66000.00"),
    ("AT", "-52.17"),
)

#: The two customs directions. One implementation serves both, so a defect in
#: it that is only tested one way survives on the other.
DIRECTIONS = [
    pytest.param("IMP", "declarations", DatasetKind.CUSTOMS_IMPORT, id="imports"),
    pytest.param("EXP", "exports", DatasetKind.CUSTOMS_EXPORT, id="exports"),
]


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(name: str, amount: str, number: str = "MISC/0001"):
    value = Decimal(amount)
    return row(
        number,
        counterparty_name=name,
        amount_excl_vat=value,
        vat_charged=value * Decimal("0.15"),
        total_incl_vat=value * Decimal("1.15"),
    )


def _rows(entries):
    return [_line(name, amount, f"MISC/{n:04d}") for n, (name, amount) in enumerate(entries, 1)]


def _flipped(entries):
    """The same file written the other way up."""
    return tuple((name, str(-Decimal(amount))) for name, amount in entries)


def _declaration(number, *, direction="IMP", **kwargs):
    if direction == "EXP":
        kwargs.setdefault("customs_duty", None)
        kwargs.setdefault("import_vat", None)
    return declaration(number, **kwargs)


def _deposit(day: int, **kwargs):
    return bank_line(
        row_number=day,
        transaction_date=date(2025, 1, 1) + timedelta(days=day - 1),
        withdrawal_amount=None,
        **kwargs,
    )


class TestTheRankingItself:
    def test_flipping_every_sign_changes_neither_the_order_nor_the_share(self):
        """The invariant the whole fix is. Which way a file is written is a
        property of the export; a concentration is a property of the trade."""
        negative = concentrated({name: Decimal(value) for name, value in REAL})
        positive = concentrated({name: Decimal(value) for name, value in _flipped(REAL)})
        assert [n for n, _ in negative.ranked] == [n for n, _ in positive.ranked]
        assert negative.share() == positive.share()
        assert negative.size == positive.size

    def test_the_totals_keep_the_signs_the_file_wrote(self):
        """Only the ordering takes the size. Reporting the figure as a positive
        would be correcting the taxpayer's own convention on their behalf."""
        ranked = concentrated({name: Decimal(value) for name, value in REAL}).ranked
        assert ranked[0] == ("R", Decimal("-151680.00"))

    def test_ties_break_by_name_so_one_file_ranks_the_same_way_twice(self):
        assert [n for n, _ in concentrated({"B": Decimal("100"), "A": Decimal("100")}).ranked] == [
            "A",
            "B",
        ]

    def test_the_whole_file_is_the_whole_file(self):
        assert concentrated({"A": Decimal("-3"), "B": Decimal("7")}).share(2) == Decimal("1")

    def test_a_share_of_nothing_is_nothing_rather_than_a_division_error(self):
        assert concentrated({"A": Decimal("0")}).share() == Decimal("0.00")

    def test_a_denominator_that_would_have_gone_negative_does_not(self):
        """Netting a reversal off the total is how a share comes back at -150%."""
        ranking = concentrated({"A": Decimal("-100000.00"), "B": Decimal("60000.00")})
        assert ranking.size == Decimal("160000.00")
        assert Decimal("0") <= ranking.share() <= Decimal("1")


class TestWhatItSaysItRankedBy:
    def test_it_says_nothing_where_every_total_points_the_same_way(self):
        """A caveat repeated on every file is a caveat nobody reads, and on the
        ordinary register there was never a second basis available."""
        assert concentrated({"A": Decimal("1"), "B": Decimal("2")}).says("supplier") == ""

    def test_it_counts_the_negatives_it_ranked_around(self):
        said = concentrated({"A": Decimal("-1"), "B": Decimal("2")}).says("supplier")
        assert "1 of these 2 supplier totals is negative" in said
        assert "by size of value rather than by sign" in said

    def test_a_file_written_entirely_one_way_is_not_counted_against_itself(self):
        """A count of a count is a sentence that makes a reader stop and count."""
        said = concentrated({"A": Decimal("-1"), "B": Decimal("-2")}).says("supplier")
        assert said.startswith("Every supplier total here is negative,")

    def test_it_agrees_with_the_number_it_just_said(self):
        one = concentrated({"A": Decimal("-1"), "B": Decimal("2"), "C": Decimal("3")})
        two = concentrated({"A": Decimal("-1"), "B": Decimal("-2"), "C": Decimal("3")})
        assert "1 of these 3 supplier totals is negative" in one.says("supplier")
        assert "2 of these 3 supplier totals are negative" in two.says("supplier")

    def test_it_settles_nothing_about_what_the_negatives_are(self):
        """A credit convention and a quarter of reversals produce the same file,
        and deciding between them from a ranking would be inventing one."""
        said = concentrated({"A": Decimal("-1")}).says("supplier")
        assert "what the negatives are is not settled by this document" in said


class TestTheRegisterThatExposedIt:
    def test_the_largest_supplier_is_the_largest_one(self):
        outcome = _outcome(case(purchases=_rows(REAL)), "PR-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["largest"] == "R"
        assert outcome.metrics["largest_value"] == "-151680.00"
        assert outcome.metrics["share"] == "45.75%"
        assert outcome.metrics["share_of"] == "331525.02"

    def test_the_smallest_line_on_the_file_is_no_longer_reported_as_the_largest(self):
        outcome = _outcome(case(purchases=_rows(REAL)), "PR-CON-001")
        assert outcome.metrics["largest"] != "AT"
        assert "Largest supplier is 0.0% of value" not in outcome.summary

    def test_the_same_register_written_the_other_way_gives_the_same_answer(self):
        negative = _outcome(case(purchases=_rows(REAL)), "PR-CON-001")
        positive = _outcome(case(purchases=_rows(_flipped(REAL))), "PR-CON-001")
        assert negative.metrics["largest"] == positive.metrics["largest"]
        assert negative.metrics["share"] == positive.metrics["share"]
        assert negative.metrics["counterparties"] == positive.metrics["counterparties"]

    def test_the_register_of_credits_says_what_it_ranked_by(self):
        outcome = _outcome(case(purchases=_rows(REAL)), "PR-CON-001")
        assert "Every supplier total here is negative" in outcome.summary
        assert "what the negatives are is not settled by this document" in outcome.summary

    def test_the_ordinary_register_says_nothing_about_signs(self):
        outcome = _outcome(case(purchases=_rows(_flipped(REAL))), "PR-CON-001")
        assert outcome.summary == "Largest supplier is 45.8% of value."


class TestARegisterThatMixesTheTwo:
    def test_a_supplier_whose_invoice_was_reversed_is_not_the_largest(self):
        """Half a million charged and half a million taken back is a supplier
        who moved nothing, and ranking on either line alone says otherwise."""
        rows = [
            _line("Reversed", "500000.00", "MISC/0001"),
            _line("Reversed", "-500000.00", "MISC/0002"),
            _line("Real", "40000.00", "MISC/0003"),
        ]
        outcome = _outcome(case(purchases=rows), "PR-CON-001")
        assert outcome.metrics["largest"] == "Real"

    def test_a_net_pointing_the_other_way_never_produces_a_share_below_zero(self):
        """The old denominator here was -40,000, and 60,000 of it read -150%."""
        rows = [_line("A", "-100000.00", "MISC/0001"), _line("B", "60000.00", "MISC/0002")]
        outcome = _outcome(case(purchases=rows), "PR-CON-001")
        assert outcome.metrics["largest"] == "A"
        assert outcome.metrics["share"] == "62.50%"


class TestWhenThereIsNothingToRank:
    def test_a_register_whose_names_all_net_to_nothing_says_so(self):
        """Naming one of them at 0% would be a figure with no content behind it,
        and naming none without saying why is the silent pass rule 2 forbids."""
        rows = [_line("A", "1000.00", "MISC/0001"), _line("A", "-1000.00", "MISC/0002")]
        outcome = _outcome(case(purchases=rows), "PR-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert "nets to nothing" in outcome.summary
        assert "largest" not in outcome.metrics
        assert outcome.metrics["counterparties"] == "1"


class TestBothRegistersShareOneImplementation:
    @pytest.mark.parametrize(
        "code,slot", [("SR-CON-001", "sales"), ("PR-CON-001", "purchases")], ids=["sales", "purchases"]
    )
    def test_a_file_of_credits_ranks_the_same_way_on_either_side(self, code, slot):
        """The sales register happened to be positive on the case that exposed
        this, which is the only reason SR-CON-001 answered correctly."""
        outcome = _outcome(case(**{slot: _rows(REAL)}), code)
        assert outcome.metrics["largest"] == "R"
        assert outcome.metrics["share"] == "45.75%"


class TestTheCustomsRegisters:
    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_an_amendment_does_not_rank_below_the_traders_it_dwarfs(self, prefix, slot, kind):
        lines = [
            _declaration(
                "BAY-1",
                direction=prefix,
                trader_name="Amended",
                customs_value=Decimal("-90000.00"),
                origin_country="DE",
            ),
            _declaration(
                "BAY-2",
                direction=prefix,
                trader_name="Acme",
                customs_value=Decimal("10000.00"),
                origin_country="CN",
            ),
        ]
        outcome = _outcome(case(**{slot: customs_register(lines, kind)}), f"{prefix}-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["largest"].startswith("Amended")
        assert outcome.metrics["top_share_percent"] == "100.00"
        assert outcome.metrics["share_of"] == "100000.00"
        assert "1 of these 2 trader totals is negative" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_it_does_not_say_the_share_is_of_the_net(self, prefix, slot, kind):
        """100% of SAR -80,000.00 is not what 100% was a share of, and a reader
        checking the arithmetic against the only figure on the line gets a
        different number every time."""
        lines = [
            _declaration(
                "BAY-1", direction=prefix, trader_name="Amended", customs_value=Decimal("-90000.00")
            ),
            _declaration("BAY-2", direction=prefix, trader_name="Acme", customs_value=Decimal("10000.00")),
        ]
        outcome = _outcome(case(**{slot: customs_register(lines, kind)}), f"{prefix}-CON-001")
        assert "declared SAR -80,000.00 net, moving SAR 100,000.00 either way" in outcome.summary
        assert "100.00% of what moved" in outcome.summary

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_where_the_value_moved_is_ranked_by_size_too(self, prefix, slot, kind):
        """Same ranking, same defect: the country carrying the movement was
        listed below one carrying a ninth of it."""
        lines = [
            _declaration(
                "BAY-1",
                direction=prefix,
                trader_name="Amended",
                customs_value=Decimal("-90000.00"),
                origin_country="DE",
            ),
            _declaration(
                "BAY-2",
                direction=prefix,
                trader_name="Acme",
                customs_value=Decimal("10000.00"),
                origin_country="CN",
            ),
        ]
        outcome = _outcome(case(**{slot: customs_register(lines, kind)}), f"{prefix}-CON-001")
        assert outcome.metrics["countries"].startswith("DE ")

    @pytest.mark.parametrize("prefix,slot,kind", DIRECTIONS)
    def test_an_ordinary_register_is_reported_exactly_as_before(self, prefix, slot, kind):
        lines = [
            _declaration("BAY-1", direction=prefix, trader_name="Acme", customs_value=Decimal("90000.00")),
            _declaration("BAY-2", direction=prefix, trader_name="Beta", customs_value=Decimal("10000.00")),
        ]
        outcome = _outcome(case(**{slot: customs_register(lines, kind)}), f"{prefix}-CON-001")
        assert outcome.metrics["traders"] == "2"
        assert outcome.metrics["largest"].startswith("Acme")
        assert outcome.metrics["top_share_percent"] == "100.00"
        assert outcome.metrics["share_of"] == outcome.metrics["value_declared"]
        assert outcome.summary == (
            "2 trader(s) account for SAR 100,000.00 of declared value; the largest 2 carry 100.00% of it."
        )


class TestTheBankStatement:
    def test_the_payers_are_ranked_by_what_they_sent(self):
        """The bank check already took the size, because two columns carry no
        sign to get wrong. It goes through the same ranking so that stays true
        of it however the movement is one day derived."""
        lines = [
            _deposit(1, deposit_amount=Decimal("90000.00"), counterparty_ref="ACME"),
            _deposit(2, deposit_amount=Decimal("1000.00"), counterparty_ref="BETA"),
        ]
        outcome = _outcome(case(statement=lines), "BNK-CON-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["largest"].startswith("ACME")
        assert outcome.metrics["value_received"] == "91000.00"
        assert outcome.metrics["top_share_percent"] == "100.00"
        assert "negative" not in outcome.summary
