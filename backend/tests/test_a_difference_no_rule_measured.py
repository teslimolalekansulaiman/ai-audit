"""A difference no rule measured, raised as an issue.

The project company's books carried 6,039,446.16 more input tax than its
return declared. No rule measures that comparison, so it reached the auditor as
a question on one panel and never as an issue to decide before the report.

A comparison no rule's flag speaks for now raises one of its own where a
material residual nothing on the case explains remains - one issue per figure,
in the catalogue's own words, and never as tax: which of the two documents is
wrong is what has not been established.
"""

from __future__ import annotations

from decimal import Decimal

from app.ai.context import EvidenceRef, Observation, RefKind
from app.domain.money import MaterialityPolicy
from app.investigation.enums import (
    EvidenceStatus,
    ReconciliationKind,
    ReconciliationStatus,
)
from app.investigation.flags import (
    DEFINITIONS_BY_CODE,
    FLAG_OF_RECONCILIATION,
    RESIDUAL_DEFINITIONS,
    RESIDUAL_PREFIX,
    consolidate_residuals,
)
from app.investigation.signals import collect
from app.rules.recon_catalogue import spec_for
from app.rules.recon_runner import Result
from app.rules.reconciliation import Bridge

D = Decimal
K = ReconciliationKind


def _result(
    kind: ReconciliationKind, declared: str, reconstructed: str, status=ReconciliationStatus.UNEXPLAINED
):
    return Result(
        spec=spec_for(kind),
        status=status,
        bridge=Bridge(
            kind=kind,
            label=kind.value,
            declared=D(declared),
            reconstructed=D(reconstructed),
            declared_source="the return",
            reconstructed_source="the books",
        ),
    )


def _raised(*results, raised=()):
    return consolidate_residuals(list(results), raised=list(raised), materiality=MaterialityPolicy())


class TestWhichComparisonsCanRaiseOne:
    def test_each_one_no_rule_s_flag_speaks_for(self):
        covered = {K.SALES, K.OUTPUT_VAT, K.PURCHASE, K.INPUT_VAT, K.OUT_OF_PERIOD_PURCHASES}
        kinds = {definition.covers_reconciliations[0] for definition in RESIDUAL_DEFINITIONS}
        assert K.BOOKS_INPUT_VAT in kinds
        assert not kinds & covered

    def test_never_the_overlap_which_is_a_question_with_four_answers(self):
        assert K.PURCHASE_POPULATION_OVERLAP not in {
            d.covers_reconciliations[0] for d in RESIDUAL_DEFINITIONS
        }

    def test_in_the_catalogue_s_words_and_with_no_tax_claimed(self):
        definition = DEFINITIONS_BY_CODE[f"{RESIDUAL_PREFIX}{K.BOOKS_INPUT_VAT.value}"]
        spec = spec_for(K.BOOKS_INPUT_VAT)
        assert definition.title == spec.title
        assert definition.recommended_step == spec.next_step
        assert definition.vat_impact_calculable is False
        assert FLAG_OF_RECONCILIATION[K.BOOKS_INPUT_VAT] == definition.code

    def test_every_code_fits_where_a_flag_is_stored(self):
        assert max(len(d.code) for d in RESIDUAL_DEFINITIONS) <= 48


class TestWhenOneIsRaised:
    def test_a_material_residual_nothing_explains(self):
        [flag] = _raised(_result(K.BOOKS_INPUT_VAT, "21768279.00", "27807725.16"))
        assert flag.definition.code == f"{RESIDUAL_PREFIX}BOOKS_INPUT_VAT"
        assert flag.amount_affected == D("6039446.16")
        assert flag.vat_impact is None
        assert flag.evidence_status is EvidenceStatus.ADDITIONAL_REQUIRED
        assert "6,039,446.16" in flag.evidence[0]

    def test_not_one_below_materiality(self):
        assert not _raised(_result(K.BOOKS_INPUT_VAT, "100000.00", "100900.00"))

    def test_not_one_the_case_already_explains_or_matched(self):
        assert not _raised(_result(K.BOOKS_INPUT_VAT, "100.00", "9000000.00", ReconciliationStatus.EXPLAINED))
        assert not _raised(_result(K.BOOKS_INPUT_VAT, "100.00", "100.00", ReconciliationStatus.MATCHED))

    def test_not_one_for_a_comparison_a_rule_s_flag_covers(self):
        assert not _raised(_result(K.INPUT_VAT, "100.00", "9000000.00"))


class TestOneFigureOneIssue:
    def test_a_net_position_raises_none_of_its_own(self):
        """Its residual is its components' again: the input tax residual, where
        there is no output tax under it."""
        assert not _raised(_result(K.BOOKS_NET_VAT, "0.00", "6039446.16"))
        [flag] = _raised(
            _result(K.BOOKS_NET_VAT, "0.00", "6039446.16"),
            _result(K.BOOKS_INPUT_VAT, "21768279.00", "27807725.16"),
        )
        assert flag.definition.code == f"{RESIDUAL_PREFIX}BOOKS_INPUT_VAT"

    def test_the_same_residual_on_two_comparisons_is_one_issue(self):
        """Two comparisons that are not made of each other, stating one figure
        to the riyal: one issue, naming both."""
        [flag] = _raised(
            _result(K.REVERSE_CHARGE_BOX_VS_SOURCES, "286875.00", "827722.53"),
            _result(K.EXEMPT_PURCHASES_VS_RETURN, "100000.00", "640847.53"),
        )
        assert flag.definition.code == min(
            f"{RESIDUAL_PREFIX}REVERSE_CHARGE_BOX_VS_SOURCES", f"{RESIDUAL_PREFIX}EXEMPT_PURCHASES_VS_RETURN"
        )
        assert len(flag.evidence) == 2

    def test_a_figure_a_rule_s_flag_already_carries_is_that_issue(self):
        from types import SimpleNamespace

        rule_flag = SimpleNamespace(amount_affected=D("6039446.16"), vat_impact=None)
        assert not _raised(_result(K.BOOKS_INPUT_VAT, "21768279.00", "27807725.16"), raised=[rule_flag])

    def test_and_its_questions_leave_with_it(self):
        """The issue and the questions are named the same way, so both
        comparisons' questions resolve to the one issue and leave the panel."""
        observations = [
            Observation(
                ref=EvidenceRef(RefKind.RECON, kind.value, 1),
                label=kind.value,
                statement=f"{kind.value} left {residual}",
                anomalous=True,
                detail={"unexplained": residual},
            )
            for kind, residual in ((K.BOOKS_INPUT_VAT, "-6039446.16"), (K.BOOKS_NET_VAT, "-6039446.16"))
        ]
        found = collect(observations=observations)
        [flag] = _raised(
            _result(K.BOOKS_NET_VAT, "0.00", "6039446.16"),
            _result(K.BOOKS_INPUT_VAT, "21768279.00", "27807725.16"),
        )
        assert set(found.causes.values()) == {f"flag:{flag.definition.code}"}
        assert not list(found.excluding(frozenset({f"flag:{flag.definition.code}"})))


class TestOnlyWhatAComparisonCanStandBehind:
    def test_a_comparison_that_runs_only_in_part_raises_none(self):
        """What it cannot yet separate is inside its residual."""
        from app.investigation.enums import ReconciliationAvailability

        partial = {
            spec.kind for spec in _catalogue() if spec.availability is ReconciliationAvailability.PARTIAL
        }
        assert partial
        assert not partial & {d.covers_reconciliations[0] for d in RESIDUAL_DEFINITIONS}

    def test_a_register_above_the_imports_in_it_is_not_a_difference(self):
        """The project company's 185 million of purchases against half a million
        of imports was 184.8 million unexplained, read both ways."""
        from app.rules.recon_runner import _status_of
        from tests.spec_fixtures import case

        result = _result(K.IMPORTS_VS_PURCHASES, "185384834.27", "540847.53")
        status, note = _status_of(case(), result.spec, result.bridge)
        assert status is ReconciliationStatus.EXPLAINED
        assert "bought at home" in note


def _catalogue():
    from app.rules.recon_catalogue import CATALOGUE

    return CATALOGUE
