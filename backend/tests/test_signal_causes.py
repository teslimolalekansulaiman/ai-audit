"""One question per cause, not one per layer that noticed it.

The screen this fixes showed the same purchase gap five times: as a
reconciliation-category rule firing, as a bridge that would not close, as a
triangle naming the odd source out, and - underneath all three - as the
consolidated issue that is also about it. Four representations before the
auditor had decided anything once, and a fifth for the input tax alongside.

Nothing was wrong with the deduplication. It ran on a key built from *which
layer noticed it*, so `RULE:RC-PUR-001`, `RECON:PURCHASE` and the triangle were
three distinct keys and all three survived. Rule 4 was being enforced by the
consolidation layer and nowhere else.

What is tested here is that a cause is resolved the same way by every layer,
and that a cause the rules already consolidated does not open a question beside
the issue it belongs to.
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.ai.context import EvidenceRef, Observation, RefKind, Unit
from app.investigation.enums import (
    RECONCILIATION_SIDES,
    ReconciliationKind,
    ReconciliationSide,
    Severity,
    SignalOrigin,
)
from app.investigation.flags import FLAG_DEFINITIONS, FLAG_OF_RULE, FLAG_OF_SIDE, RESIDUAL_PREFIX
from app.investigation.signals import Signal, cause_for_key, collect, from_observations, raised_by_auditor

D = Decimal


def _rule(code: str, statement: str = "A rule fired.") -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RULE, code, 1),
        label=code,
        statement=statement,
        value=D("2"),
        unit=Unit.COUNT,
        anomalous=True,
        severity=Severity.HIGH,
        detail={"vat_impact": "4340.06"},
    )


def _recon(kind: ReconciliationKind, statement: str = "A bridge would not close.") -> Observation:
    return Observation(
        ref=EvidenceRef(RefKind.RECON, kind.value, 1),
        label=kind.value,
        statement=statement,
        value=D("4340.06"),
        unit=Unit.MONEY,
        anomalous=True,
        detail={"unexplained": "4340.06"},
    )


class TestACauseIsResolvedTheSameWayEverywhere:
    def test_a_rule_resolves_to_the_flag_it_raises(self):
        """Never to its own code. The consolidation layer has already decided
        which rules are one issue, and a second answer here would disagree with
        it on exactly the cases where it matters."""
        code = next(iter(FLAG_OF_RULE))
        signal = from_observations([_rule(code)])[0]
        assert signal.cause == f"flag:{FLAG_OF_RULE[code]}"

    def test_a_rule_belonging_to_no_flag_keeps_its_own_cause(self):
        """It stands on its own rather than being merged into something it was
        never shown to be part of."""
        signal = from_observations([_rule("ZZ-NOT-A-REAL-RULE")])[0]
        assert signal.cause == "rule:ZZ-NOT-A-REAL-RULE"

    def test_a_reconciliation_resolves_to_the_flag_covering_its_side(self):
        signal = from_observations([_recon(ReconciliationKind.PURCHASE)])[0]
        assert signal.cause == f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"

    def test_the_base_and_the_tax_on_one_side_are_one_cause(self):
        """188,164.81 against 159,230.99, and 28,224.72 against 23,884.66, are
        two readings of one disagreement between the register and the return."""
        base = from_observations([_recon(ReconciliationKind.PURCHASE)])[0]
        tax = from_observations([_recon(ReconciliationKind.INPUT_VAT)])[0]
        assert base.cause == tax.cause

    def test_a_reconciliation_on_a_side_no_flag_covers_keeps_its_own(self):
        signal = from_observations([_recon(ReconciliationKind.BOOKS_RECEIVABLES)])[0]
        assert signal.cause.startswith("recon:") or signal.cause.startswith("flag:")
        assert signal.cause != f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"

    @pytest.mark.parametrize(
        "kind",
        [ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN, ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN],
    )
    def test_a_listing_against_its_own_box_is_not_the_register_failing_to_add_up(self, kind):
        """Both sit on the purchases side; only one of them is the disagreement
        the flag is about. Resolved by side, a question about exempt purchases
        the register never carried reached the auditor as the purchase register
        failing to add up to the return."""
        signal = from_observations([_recon(kind)])[0]
        # Its own cause - the comparison's, or the flag raised for a residual
        # on it that no rule measures - and never the register's.
        assert signal.cause in {f"recon:{kind.value}", f"flag:{RESIDUAL_PREFIX}{kind.value}"}
        assert signal.cause != f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"
        assert cause_for_key(signal.key) == signal.cause


class TestTheSameGapIsOneQuestion:
    def _purchase_rule(self) -> str:
        return next(
            rule for rule, flag in FLAG_OF_RULE.items() if flag == FLAG_OF_SIDE[ReconciliationSide.PURCHASES]
        )

    def test_a_rule_and_a_bridge_about_one_gap_collapse(self):
        found = collect(
            observations=[
                _rule(self._purchase_rule(), "SAR 28,933.82 remains unexplained."),
                _recon(ReconciliationKind.PURCHASE, "188,164.81 against 159,230.99."),
                _recon(ReconciliationKind.INPUT_VAT, "28,224.72 against 23,884.66."),
            ]
        )
        assert len(found) == 1, [signal.statement for signal in found]

    def test_unrelated_causes_are_left_alone(self):
        """The collapse is by cause, not a blanket merge. Two different facts
        stay two questions however similar their wording."""
        found = collect(
            observations=[
                _rule(self._purchase_rule()),
                _rule("ZZ-NOT-A-REAL-RULE"),
                _rule("ZZ-ANOTHER-UNMAPPED"),
            ]
        )
        assert len(found) == 3

    def test_an_auditor_question_is_never_merged_into_a_measured_one(self):
        """It needs no rule behind it and must not be absorbed into one."""
        found = collect(
            observations=[_rule(self._purchase_rule())],
            raised=[raised_by_auditor(statement="The suppliers share a bank account.")],
        )
        assert len(found) == 2
        assert any(signal.origin is SignalOrigin.AUDITOR_RAISED for signal in found)

    def test_a_signal_with_no_cause_still_stands_on_its_own(self):
        """Better to show something twice than to merge two things that were
        never shown to be the same."""
        first = Signal(origin=SignalOrigin.DOCUMENT_READING, key="a", statement="One.")
        second = Signal(origin=SignalOrigin.DOCUMENT_READING, key="b", statement="Two.")
        assert len(collect(raised=[first, second])) == 2
        assert first.grouping == "a"


class TestTheDeclarationIsWhole:
    def test_every_covered_side_names_a_flag_that_exists(self):
        codes = {definition.code for definition in FLAG_DEFINITIONS}
        assert set(FLAG_OF_SIDE.values()) <= codes

    def test_no_two_flags_claim_the_same_side(self):
        """Two would make the cause of a bridge depend on iteration order."""
        claimed = [side for d in FLAG_DEFINITIONS for side in d.covers_sides]
        assert len(claimed) == len(set(claimed)), claimed

    @pytest.mark.parametrize("side", [ReconciliationSide.SALES, ReconciliationSide.PURCHASES])
    def test_both_register_sides_are_covered(self, side):
        """These are the two the triangle is drawn for. A side the triangle
        reaches and no flag covers is a question that cannot collapse."""
        assert side in FLAG_OF_SIDE

    def test_a_flag_covering_a_side_names_the_pair_the_side_is_diagnosed_from(self):
        """One fact, declared once: the two comparisons whose disagreement the
        flag collapses are the two the side's verdict is read from, and both
        sit on the side the flag covers."""
        from app.investigation.service import _DIAGNOSED_FROM

        for definition in FLAG_DEFINITIONS:
            for side in definition.covers_sides:
                pair = definition.covers_reconciliations
                assert len(pair) == 2, definition.code
                assert _DIAGNOSED_FROM[side] == pair
                assert all(RECONCILIATION_SIDES[kind] is side for kind in pair), definition.code


class TestTheRowSaysWhatFoundIt:
    """The badge an auditor reads without opening anything.

    Several against one issue is the visible form of the collapse: the same gap
    used to arrive as three separate questions beside it, and a row that cannot
    say they were one thing reads as a quarter of the story.
    """

    def test_a_reconciliation_flag_names_both_kinds_of_check(self):
        from app.investigation.service import _found_by

        code = FLAG_OF_SIDE[ReconciliationSide.PURCHASES]
        assert _found_by(code, has_rules=True) == ["Rule", "Reconciliation"]

    def test_a_flag_covering_no_side_claims_only_the_rule(self):
        """Conservative on purpose. A badge that is right most of the time is
        one an auditor cannot rely on."""
        from app.investigation.service import _found_by

        covered = set(FLAG_OF_SIDE.values())
        other = next(d.code for d in FLAG_DEFINITIONS if d.code not in covered)
        assert _found_by(other, has_rules=True) == ["Rule"]

    def test_an_issue_with_no_rule_results_claims_nothing(self):
        from app.investigation.service import _found_by

        assert _found_by(FLAG_OF_SIDE[ReconciliationSide.SALES], has_rules=False) == ["Reconciliation"]

    def test_an_unknown_code_claims_only_what_it_can_see(self):
        from app.investigation.service import _found_by

        assert _found_by("NOT-A-FLAG", has_rules=True) == ["Rule"]
        assert _found_by("NOT-A-FLAG", has_rules=False) == []


class TestWhatWasStoredBeforeCausesExisted:
    """A case that ran under the old rules already holds the duplicates.

    Filtering only new signals would leave that screen wrong for as long as the
    case lives, and an auditor is not going to re-run a round to fix a list.
    """

    def _stored(self, key: str, state=None):
        from app.investigation.enums import HypothesisState, SignalOrigin

        return SimpleNamespace(
            signal_key=key,
            state=state or HypothesisState.PROPOSED,
            # What every stored question carries. Read since an investigator's
            # question can give way to a measured one stating its figure.
            origin=SignalOrigin.DETERMINISTIC_EXCEPTION,
            amount_at_stake=None,
        )

    def test_a_question_the_rules_now_consolidate_is_taken_off_the_panel(self):
        from app.investigation.hypothesis_service import _only_outside_the_checks

        issues = frozenset({f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"})
        records = [
            self._stored("rule:RC-PUR-001"),
            self._stored("recon:PURCHASE"),
            self._stored("xdoc:PURCHASES:odd-VAT_RETURN"),
        ]
        assert _only_outside_the_checks(records, issues) == []

    def test_what_no_check_covers_stays(self):
        from app.investigation.hypothesis_service import _only_outside_the_checks

        issues = frozenset({f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"})
        law = self._stored("law:VAT_IR_ART50_AR_V1")
        mine = self._stored("auditor:suppliers-share-an-account")
        kept = _only_outside_the_checks([law, mine, self._stored("recon:PURCHASE")], issues)
        assert kept == [law, mine]

    def test_two_unsettled_questions_about_one_cause_become_one(self):
        """The same collapse collect() does, applied to what was stored before
        it did - for a cause no flag covers, so nothing absorbs them."""
        from app.investigation.hypothesis_service import _only_outside_the_checks

        first = self._stored("rule:ZZ-UNMAPPED")
        second = self._stored("rule:ZZ-UNMAPPED")
        assert _only_outside_the_checks([first, second], frozenset()) == [first]

    def test_a_settled_question_is_never_hidden(self):
        """It is the record of a decision. Hiding it would lose what the
        auditor concluded and why, which is the one thing the panel holds that
        cannot be recomputed."""
        from app.investigation.enums import HypothesisState
        from app.investigation.hypothesis_service import _only_outside_the_checks

        issues = frozenset({f"flag:{FLAG_OF_SIDE[ReconciliationSide.PURCHASES]}"})
        decided = self._stored("recon:PURCHASE", HypothesisState.CONFIRMED)
        dismissed = self._stored("rule:RC-PUR-001", HypothesisState.DISMISSED)
        assert _only_outside_the_checks([decided, dismissed], issues) == [decided, dismissed]
