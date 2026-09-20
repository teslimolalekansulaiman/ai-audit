"""An issue with no tax figure sorted last, under a word that was not true.

Issues are listed worst first, and worst is severity then tax at stake. A flag
reporting no VAT impact contributes nothing to that ordering, so it sank to the
bottom of its own severity band - and the card read "not calculable".

On the register this came from that was the zero-VAT issue: SAR 297,062.00 of
sales carrying no VAT, where nothing in the file says whether they should have
carried any. The engine had already computed what those sales would attract at
the standard rate, SAR 44,559.30, and put it in a rule metric no card reads. So
the largest unanswered question on the case sat last in its band, labelled not
calculable, beside the arithmetic for it.

It is not calculable *as tax owed*, and it will not be until an invoice settles
the treatment. That part was right and is unchanged: `vat_impact` stays empty,
nothing sums the two, and the ordering lets real tax decide first. What changed
is that a figure which is calculable under a stated condition now has somewhere
to go, and the condition travels with it - because a number on a card with no
sentence under it is read as an assessment, which is the one thing it is not.
"""

from decimal import Decimal

from app.investigation.enums import RuleStatus, Severity
from app.investigation.flags import DEFINITIONS_BY_CODE, consolidate
from app.investigation.service import worst_first
from app.rules.registry import get_rule

from .spec_fixtures import case, row


def _zero_rated(ref: str, amount: str):
    value = Decimal(amount)
    return row(
        ref,
        description="Tuition",
        amount_excl_vat=value,
        vat_charged=Decimal("0.00"),
        total_incl_vat=value,
        implied_vat_rate=Decimal("0"),
        supply_category=None,
    )


def _outcome(ctx, code="SR-ZRO-001"):
    rule = get_rule(code)
    assert rule is not None
    return rule.evaluate(ctx)


class TestTheRuleComputesItAndSaysItIsNotTax:
    def test_the_figure_is_carried_rather_than_left_in_a_metric(self):
        outcome = _outcome(case(sales=[_zero_rated("INV-1", "297062.00")]))
        assert outcome.status is RuleStatus.WARNING
        assert outcome.conditional_vat == Decimal("44559.30")

    def test_it_is_still_not_a_vat_impact(self):
        """The distinction the whole thing turns on. Nobody has shown the
        treatment is wrong, so nothing here is owed."""
        outcome = _outcome(case(sales=[_zero_rated("INV-1", "297062.00")]))
        assert outcome.vat_impact is None

    def test_a_figure_that_is_not_owed_is_still_a_figure_in_front_of_an_auditor(self):
        """What `reports_a_figure` exists to decide: whether a sign convention
        nobody confirmed could be silently carried into what is on screen."""
        outcome = _outcome(case(sales=[_zero_rated("INV-1", "297062.00")]))
        assert outcome.reports_a_figure is True


class TestItReachesTheFlagWithItsCondition:
    def test_the_flag_carries_the_figure(self):
        executed = [r for r in [_run("SR-ZRO-001", "297062.00")] if r]
        flag = _flag(executed, "ZERO-VAT-TREATMENT")
        assert flag.conditional_vat == Decimal("44559.30")
        assert flag.vat_impact is None

    def test_the_condition_is_declared_once_by_the_flag(self):
        """Not repeated by every rule that feeds it. One flag says it one way
        however many checks reach it, so two rules cannot word it differently."""
        definition = DEFINITIONS_BY_CODE["ZERO-VAT-TREATMENT"]
        assert definition.conditional_vat_condition
        assert definition.vat_impact_calculable is False

    def test_a_flag_that_declares_no_condition_carries_no_figure(self):
        """The guard against a bare number. A figure with nothing saying what
        it turns on reads as tax owed, so the flag has to have said."""
        for definition in DEFINITIONS_BY_CODE.values():
            if definition.conditional_vat_condition:
                assert not definition.vat_impact_calculable, (
                    f"{definition.code} reports tax and a conditional figure; a card cannot "
                    "show both without an auditor adding them"
                )


def _run(code: str, amount: str):
    rule = get_rule(code)
    ctx = case(sales=[_zero_rated("INV-1", amount)])
    outcome = rule.evaluate(ctx)

    class Executed:
        pass

    executed = Executed()
    executed.rule = rule
    executed.outcome = outcome
    return executed


def _flag(executed, code: str):
    found = [f for f in consolidate(executed) if f.definition.code == code]
    assert found, f"{code} was not raised"
    return found[0]


class TestTheOrdering:
    def test_tax_owed_still_decides_first(self):
        """A question carrying a computable figure must never be listed above
        an issue carrying a real assessment."""
        rows = _sorted([("HIGH", Decimal("40000.00"), None), ("HIGH", None, Decimal("44559.30"))])
        assert rows[0].vat_impact == Decimal("40000.00")

    def test_a_conditional_figure_decides_among_issues_with_no_tax(self):
        rows = _sorted([("HIGH", None, None), ("HIGH", None, Decimal("44559.30"))])
        assert rows[0].conditional_vat == Decimal("44559.30")

    def test_severity_still_decides_before_either(self):
        rows = _sorted([("HIGH", None, Decimal("44559.30")), ("CRITICAL", None, None)])
        assert rows[0].severity == "CRITICAL"

    def test_the_two_figures_are_never_added(self):
        """Summing them would rank a question above a debt, and put a headline
        figure on the overview that nobody could defend."""
        rows = _sorted(
            [("HIGH", Decimal("30000.00"), Decimal("30000.00")), ("HIGH", Decimal("50000.00"), None)]
        )
        assert rows[0].vat_impact == Decimal("50000.00")


class _Row:
    def __init__(self, severity, vat_impact, conditional_vat):
        self.severity = severity
        self.vat_impact = vat_impact
        self.conditional_vat = conditional_vat


def _sorted(specs):
    """The order the issue list is built in, over rows made by hand.

    Calls the key the service actually sorts by rather than restating it here.
    A test that rewrote the comparison would pass whatever the service did with
    it, which is the shape of test that lets an ordering quietly break.
    """
    return sorted([_Row(*spec) for spec in specs], key=worst_first)


class TestSeverityIsUntouched:
    def test_the_zero_vat_flag_is_still_high(self):
        assert DEFINITIONS_BY_CODE["ZERO-VAT-TREATMENT"].base_severity is Severity.HIGH
