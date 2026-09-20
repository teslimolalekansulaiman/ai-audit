"""Six findings that were artefacts of a minus sign, and the line they sit behind.

A school's purchase register arrived with all 78 lines negative and tying to
the return exactly. Six checks read those signs through and reported them
against the taxpayer:

    VAT-MATH-021  Critical  input VAT over-declared by      171,508.68
    REC-INP-001   Critical  recoverable input VAT by        171,508.68
    RC-PUR-001    High      purchases unexplained         2,286,782.64
    RC-PUR-002    High      input tax unexplained           343,017.36
    PR-NEG-001    Medium    78 negative lines, most likely credit notes
    PR-NEG-002    Medium    a supplier credited more than billed

Not one of them is about the taxpayer. Two are Critical, and a screen of false
Criticals is how an auditor learns to scroll past the real ones.

The engine refused to fix this for a good reason, and the reason still holds:
deciding that an all-negative register means a sign convention rather than a
quarter of reversals invents an accounting convention, and inventing is
forbidden. What changed is that the question need not be decided - it can be
*asked of the file*. A register whose amounts read as magnitudes agree with the
box they belong to, and disagree with it as written, has answered. That is
subtraction over two documents the taxpayer filed.

So this module holds both halves, and the second matters more than the first.
Where the file answers, the six do not arise. Where it does not - no return, a
figure that ties neither way, a mixed-sign register, too few lines - nothing is
decided, every amount passes through exactly as written, and the six stand.
A fix that could not tell those apart would be the same defect pointed the
other way.
"""

from datetime import date
from decimal import Decimal

import pytest

import app.rules.spec_rules  # noqa: F401 - rules register on import
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.profile import ObservationKind, profile
from app.rules.registry import get_rule
from app.rules.sign import settle

from .spec_fixtures import case, credit_note, row, vat_return

#: The figures the school's file actually carried.
NET = Decimal("1143391.32")
VAT = Decimal("171508.68")
LINES = 78

#: The six, by the registry each lives in. They were fixed together because
#: they fail together, and four of them could not have been reached by a list.
SPEC_RULES = ("VAT-MATH-021", "REC-INP-001")
RULEBOOK_RULES = ("RC-PUR-001", "RC-PUR-002", "PR-NEG-001", "PR-NEG-002")


def negative_register(lines: int = LINES, net: Decimal = NET, vat: Decimal = VAT):
    """``lines`` purchase lines, every one negative, summing to exactly -net/-vat."""
    per_net = (net / lines).quantize(Decimal("0.01"))
    per_vat = (per_net * Decimal("0.15")).quantize(Decimal("0.01"))
    rows = []
    for n in range(lines):
        this_net = net - per_net * (lines - 1) if n == lines - 1 else per_net
        this_vat = vat - per_vat * (lines - 1) if n == lines - 1 else per_vat
        rows.append(
            row(
                f"PINV-{n:04d}",
                invoice_date=date(2025, 2, 1 + n % 27),
                amount_excl_vat=-this_net,
                vat_charged=-this_vat,
                total_incl_vat=-(this_net + this_vat),
            )
        )
    return rows


def purchase_return(*, net: Decimal | None = NET, vat: Decimal | None = VAT):
    """A return stating what it bought, with the sales side deliberately nil."""
    amounts = {"standard_rated_sales": Decimal("0.00")}
    vats = {"standard_rated_sales": Decimal("0.00")}
    if net is not None:
        amounts["total_purchases"] = net
        amounts["standard_rated_purchases"] = net
    if vat is not None:
        vats["standard_rated_purchases"] = vat
    return vat_return(amounts=amounts, vats=vats)


def verdicts(ctx) -> dict[str, RuleStatus]:
    """All six, from whichever registry each one lives in."""
    found = {o.rule_id: o.status for o in run(ctx).outcomes if o.rule_id in SPEC_RULES}
    for code in RULEBOOK_RULES:
        rule = get_rule(code)
        assert rule is not None, f"{code} is not registered"
        found[code] = rule.evaluate(ctx).status
    return found


class TestWhereTheReturnAnswers:
    def test_none_of_the_six_is_raised(self):
        ctx = case(purchases=negative_register(), returned=purchase_return())
        for code, status in verdicts(ctx).items():
            assert status is RuleStatus.PASSED, f"{code} still fires: {status}"

    def test_the_register_is_read_as_the_return_says(self):
        ctx = case(purchases=negative_register(), returned=purchase_return())
        view = ctx.register(DatasetKind.PURCHASE_REGISTER)
        assert view.total_amount == NET
        assert view.total_vat == VAT
        assert all(r.amount_excl_vat > 0 for r in view.rows)

    def test_the_engine_says_it_re_read_the_file(self):
        """A register silently negated would be worse than the signs it fixed."""
        ctx = case(purchases=negative_register(), returned=purchase_return())
        kinds = [o.kind for o in profile(ctx)]
        assert ObservationKind.SIGN_SETTLED in kinds
        assert ObservationKind.ALL_NEGATIVE not in kinds

    def test_what_it_says_names_both_readings_and_the_box(self):
        ctx = case(purchases=negative_register(), returned=purchase_return())
        said = next(o for o in profile(ctx) if o.kind is ObservationKind.SIGN_SETTLED)
        assert str(NET) in said.statement
        assert str(-NET) in said.statement
        assert said.detail["settled against"] == "total_purchases"
        assert said.detail["lines re-read"] == str(LINES)

    def test_it_explains_nothing_and_withholds_nothing(self):
        """It is an answer, not a limitation. There is nothing left to qualify."""
        ctx = case(purchases=negative_register(), returned=purchase_return())
        said = next(o for o in profile(ctx) if o.kind is ObservationKind.SIGN_SETTLED)
        assert said.suppresses is False
        assert said.qualifies == ()
        assert said.covers == frozenset()

    def test_the_tax_line_can_answer_where_the_value_line_is_blank(self):
        """A workbook may carry a readable VAT box and an unreadable total."""
        ctx = case(purchases=negative_register(), returned=purchase_return(net=None))
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is not None

    def test_a_sales_register_is_settled_the_same_way(self):
        """One implementation, both sides. A defect tested on one survives on
        the other, which is how this pair of registries got into trouble."""
        sales = [
            row(
                f"SINV-{n:04d}",
                amount_excl_vat=Decimal("-1000.00"),
                vat_charged=Decimal("-150.00"),
                total_incl_vat=Decimal("-1150.00"),
            )
            for n in range(10)
        ]
        returned = vat_return(
            amounts={"standard_rated_sales": Decimal("10000.00"), "total_sales": Decimal("10000.00")},
            vats={"standard_rated_sales": Decimal("1500.00")},
        )
        view = case(sales=sales, returned=returned).register(DatasetKind.SALES_REGISTER)
        assert view.total_amount == Decimal("10000.00")


class TestWhereTheFileCannotAnswer:
    """Every one of these leaves the six standing, and that is the point."""

    def test_no_return_settles_nothing(self):
        ctx = case(purchases=negative_register())
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).total_amount == -NET

    def test_a_register_that_ties_neither_way_settles_nothing(self):
        """The quarter of genuine reversals. The return says it bought a
        million riyals of goods; the register shows neither that nor its
        negative, so nothing has been established about anything."""
        ctx = case(
            purchases=negative_register(),
            returned=purchase_return(net=Decimal("900000.00"), vat=Decimal("135000.00")),
        )
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None

    def test_the_findings_still_fire_when_nothing_is_settled(self):
        ctx = case(
            purchases=negative_register(),
            returned=purchase_return(net=Decimal("900000.00"), vat=Decimal("135000.00")),
        )
        assert verdicts(ctx)["PR-NEG-001"] is RuleStatus.WARNING

    def test_an_all_negative_register_still_says_it_is_all_negative(self):
        """Rule 2b, intact: the doubt is reported and the auditor decides."""
        ctx = case(purchases=negative_register())
        kinds = [o.kind for o in profile(ctx)]
        assert ObservationKind.ALL_NEGATIVE in kinds
        assert ObservationKind.SIGN_SETTLED not in kinds

    def test_a_register_already_agreeing_as_written_is_left_alone(self):
        """A negative declared figure and a negative register agree. There was
        never a question, so answering one would be inventing it."""
        ctx = case(
            purchases=negative_register(),
            returned=purchase_return(net=-NET, vat=-VAT),
        )
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None

    def test_a_mixed_sign_register_is_never_settled(self):
        """A negative among positives is a reversal, which is a finding about
        the taxpayer and not a property of the export."""
        rows = negative_register()
        rows[0] = row("PINV-0000", amount_excl_vat=Decimal("50.00"), vat_charged=Decimal("7.50"))
        ctx = case(purchases=rows, returned=purchase_return())
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None

    @pytest.mark.parametrize("lines", [1, 2, 4])
    def test_too_few_lines_to_tell_luck_from_a_convention(self, lines):
        net = Decimal("1000.00") * lines
        ctx = case(
            purchases=negative_register(lines, net, net * Decimal("0.15")),
            returned=purchase_return(net=net, vat=net * Decimal("0.15")),
        )
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None


class TestWhatItDoesNotDisturb:
    def test_a_credit_note_keeps_its_sign_and_keeps_reducing(self):
        """The sign never identified a credit note - the invoice it references
        does, because both conventions for writing one are in use. Flipping a
        note would turn a reduction into a purchase."""
        rows = negative_register(9, Decimal("9000.00"), Decimal("1350.00"))
        note = credit_note(
            "CN-0001",
            against="PINV-0000",
            amount_excl_vat=Decimal("-500.00"),
            vat_charged=Decimal("-75.00"),
            total_incl_vat=Decimal("-575.00"),
        )
        rows.append(note)
        ctx = case(
            purchases=rows,
            returned=purchase_return(net=Decimal("8500.00"), vat=Decimal("1275.00")),
        )
        view = ctx.register(DatasetKind.PURCHASE_REGISTER)
        assert view.sign_settled is not None
        assert view.total_amount == Decimal("8500.00"), "the note must still reduce the period"
        assert view.sign_settled.notes_left_alone == 1

    def test_an_ordinary_register_is_untouched(self):
        ctx = case(purchases=[row(f"P-{n}") for n in range(8)], returned=purchase_return())
        assert ctx.register(DatasetKind.PURCHASE_REGISTER).sign_settled is None

    def test_settling_twice_does_not_flip_twice(self):
        """The context settles on construction, and something rebuilding one
        from the same views must not undo the reading."""
        ctx = case(purchases=negative_register(), returned=purchase_return())
        view = ctx.register(DatasetKind.PURCHASE_REGISTER)
        assert settle(view, ctx.vat_return(), ctx.tolerance) is None
        assert view.total_amount == NET
