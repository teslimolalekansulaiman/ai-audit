"""One figure, one cause.

Purchases dated outside the period arrived as three things: the flag from the
rule that dated them, a residual on the comparison that measured them, and the
register-against-return edge of the purchases triangle - 153,913.04 three times,
the last eleven halalas short for a box's rounding. A residual with no output
tax under it is the input tax residual again on the net comparison, to the
riyal. Each layer named what it saw for itself, so nothing collapsed.

A comparison now takes the cause of a signal stating its figure: a rule's first,
because the rule measured the population; otherwise the earlier comparison's.
Two rules are never merged on a figure.
"""

from __future__ import annotations

from decimal import Decimal

from app.ai.context import EvidenceRef, Observation, RefKind
from app.investigation.enums import ReconciliationKind, SignalOrigin
from app.investigation.hypothesis_service import _only_outside_the_checks
from app.investigation.models import Hypothesis
from app.investigation.signals import Signal, collect, from_observations

D = Decimal


def _rule(code: str, vat: str) -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RULE, code, 1),
        label=code,
        statement=f"{code} fired",
        anomalous=True,
        detail={"vat_impact": vat},
    )


def _recon(kind: ReconciliationKind, residual: str) -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RECON, kind.value, 1),
        label=kind.value,
        statement=f"{kind.value} left {residual}",
        anomalous=True,
        detail={"unexplained": residual},
    )


def _edge(vat: str) -> Signal:
    """The purchases triangle's register-against-return edge, as it is raised."""
    return Signal(
        origin=SignalOrigin.CROSS_DOCUMENT_OBSERVATION,
        key="xdoc:PURCHASES:REGISTER-RETURN",
        statement="Purchases, register against return: VAT differs",
        amount=D(vat),
        cause="flag:PURCHASE-RECON",
    )


class TestTheOutOfPeriodPurchasesAreOneIssue:
    def test_the_comparison_measuring_them_is_the_flag_s_population(self):
        [signal] = from_observations([_recon(ReconciliationKind.OUT_OF_PERIOD_PURCHASES, "153913.04")])
        assert signal.cause == "flag:PERIOD-ALLOCATION"

    def test_the_triangle_edge_stating_the_same_figure_joins_it(self):
        found = collect(
            observations=[
                _rule("PR-PER-001", "153913.04"),
                _recon(ReconciliationKind.OUT_OF_PERIOD_PURCHASES, "153913.04"),
            ],
            raised=[_edge("153912.93")],
        )
        assert found.causes["xdoc:PURCHASES:REGISTER-RETURN"] == "flag:PERIOD-ALLOCATION"
        assert [signal.grouping for signal in found] == ["flag:PERIOD-ALLOCATION"]

    def test_and_so_leaves_with_the_issue_it_is_part_of(self):
        found = collect(observations=[_rule("PR-PER-001", "153913.04")], raised=[_edge("153912.93")])
        assert not list(found.excluding(frozenset({"flag:PERIOD-ALLOCATION"})))


class TestWhatAFigureCanAndCannotJoin:
    def test_two_comparisons_stating_one_residual_are_one_question(self):
        """The input tax residual seen again on the net comparison, with no
        output tax under it."""
        found = collect(
            observations=[
                _recon(ReconciliationKind.BOOKS_INPUT_VAT, "6039446.16"),
                _recon(ReconciliationKind.BOOKS_NET_VAT, "-6039446.16"),
            ]
        )
        assert len(found) == 1
        assert found.causes["recon:BOOKS_NET_VAT"] == found.causes["recon:BOOKS_INPUT_VAT"]

    def test_two_rules_of_equal_value_stay_two(self):
        """Each measured a population of its own; equal totals are a
        coincidence a figure cannot rule out."""
        found = collect(observations=[_rule("PR-RAT-001", "50000.00"), _rule("PR-DUP-001", "50000.00")])
        assert len({signal.grouping for signal in found}) == 2

    def test_a_figure_differing_by_more_than_a_riyal_is_another_figure(self):
        found = collect(observations=[_rule("PR-PER-001", "153913.04")], raised=[_edge("153900.00")])
        assert found.causes["xdoc:PURCHASES:REGISTER-RETURN"] == "flag:PURCHASE-RECON"

    def test_small_figures_agreeing_are_not_merged(self):
        found = collect(observations=[_rule("PR-PER-001", "40.00")], raised=[_edge("40.00")])
        assert found.causes["xdoc:PURCHASES:REGISTER-RETURN"] == "flag:PURCHASE-RECON"


class TestAQuestionAlreadyStored:
    def test_is_read_under_the_cause_the_round_counted_it_under(self):
        """A stored question carries only its key. Reasoned about afresh, the
        triangle edge's key resolves to the purchase register's flag; the round
        knew it was the period flag's figure."""
        stored = Hypothesis(signal_key="xdoc:PURCHASES:REGISTER-RETURN")
        issues = frozenset({"flag:PERIOD-ALLOCATION"})
        causes = {"xdoc:PURCHASES:REGISTER-RETURN": "flag:PERIOD-ALLOCATION"}

        assert _only_outside_the_checks([stored], issues, causes) == []
        assert _only_outside_the_checks([stored], issues) == [stored]
