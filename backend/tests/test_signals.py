"""Where the reason to look comes from.

The property under test throughout is the one the investigation degrades on:
a deployment with no model configured still raises every signal that arithmetic
can raise. What it loses is the explanation, not the evidence.
"""

from decimal import Decimal

from app.ai.context import EvidenceRef, Observation, RefKind, Unit
from app.domain.documents import DocumentKind
from app.investigation.enums import ReconciliationSide, Severity, SignalOrigin
from app.investigation.flags import FLAG_OF_SIDE
from app.investigation.signals import (
    Signal,
    collect,
    from_observations,
    from_triangles,
    raised_by_auditor,
)
from app.rules.triangle import Leg, SourceKey, Triangle


def _observation(
    kind: RefKind = RefKind.RULE,
    key: str = "SR-014",
    *,
    anomalous: bool = True,
    severity: Severity | None = Severity.HIGH,
    detail: dict | None = None,
    round_number: int = 1,
    needs: tuple[DocumentKind, ...] = (),
) -> Observation:
    return Observation(
        ref=EvidenceRef(kind, key, round_number),
        label="Zero-rated sales without export evidence",
        statement="18 zero-rated lines carry no customs declaration reference.",
        value=Decimal(18),
        unit=Unit.COUNT,
        anomalous=anomalous,
        severity=severity,
        detail=detail or {"vat_impact": "45000.00"},
        needs=needs,
    )


def _leg(
    left: SourceKey,
    right: SourceKey,
    *,
    vat: Decimal | None,
    blocked: str = "",
) -> Leg:
    return Leg(
        left=left,
        right=right,
        label=f"{left.value} vs {right.value}",
        meaning="They disagree.",
        net_difference=vat * 10 if vat is not None else None,
        vat_difference=vat,
        blocked=blocked,
    )


def _triangle(*legs: Leg) -> Triangle:
    return Triangle(
        side=ReconciliationSide.SALES,
        label="Sales and output VAT",
        sources=(),
        legs=legs,
    )


# ------------------------------------------------------- what becomes a signal
def test_only_anomalous_observations_become_signals():
    """A measurement inside its band answered its question.

    Opening an investigation into it would be manufacturing work rather than
    finding it, and would bury the ones that mean something.
    """
    signals = from_observations([_observation(anomalous=True), _observation(key="SR-015", anomalous=False)])
    assert [signal.key for signal in signals] == ["rule:SR-014"]


def test_a_rule_is_a_deterministic_exception():
    (signal,) = from_observations([_observation(RefKind.RULE)])
    assert signal.origin is SignalOrigin.DETERMINISTIC_EXCEPTION
    assert signal.flag_code == "SR-014"


def test_a_reconciliation_is_its_own_origin():
    (signal,) = from_observations([_observation(RefKind.RECON, "OUTPUT_VAT")])
    assert signal.origin is SignalOrigin.RECONCILIATION_DIFFERENCE


def test_a_probe_is_deterministic_even_though_a_model_chose_the_question():
    """What settles the origin is what measured it, not who asked.

    A probe runs over a single dataset, so it cannot be a cross-document
    observation however it came to be written.
    """
    (signal,) = from_observations([_observation(RefKind.PROBE, "zero-rated-concentration")])
    assert signal.origin is SignalOrigin.DETERMINISTIC_EXCEPTION


def test_the_key_is_stable_across_rounds_but_the_refs_are_not():
    """The same question in round 2 must find round 1's hypothesis.

    A key carrying the round would open a new one every round and lose
    everything the previous had established - while the refs must keep the
    round, because a finding that cited round 1 has to keep citing round 1.
    """
    first = from_observations([_observation(round_number=1)])[0]
    second = from_observations([_observation(round_number=2)])[0]

    assert first.key == second.key
    assert first.refs != second.refs
    assert first.refs == ("rule:SR-014@r1",)


def test_the_amount_is_read_from_the_detail_not_from_the_measured_value():
    """``value`` is a count for a rule and a percentage for a probe.

    Reading it as money would put "18" into a column of riyals.
    """
    (signal,) = from_observations([_observation(detail={"vat_impact": "45000.00"})])
    assert signal.amount == Decimal("45000.00")


def test_a_missing_amount_stays_missing_rather_than_becoming_zero():
    (signal,) = from_observations([_observation(detail={"records_evaluated": "200"})])
    assert signal.amount is None


def test_an_unparseable_amount_does_not_take_the_signal_down():
    (signal,) = from_observations([_observation(detail={"vat_impact": "not a number"})])
    assert signal.amount is None
    assert signal.key == "rule:SR-014"


def test_what_would_settle_it_is_carried_through():
    (signal,) = from_observations([_observation(needs=(DocumentKind.CUSTOMS_EXPORT,))])
    assert signal.needs == (DocumentKind.CUSTOMS_EXPORT,)


# ------------------------------------------------------ documents disagreeing
def test_the_odd_source_out_is_one_signal_not_three():
    """Rule 4 at the layer that is meant to enforce it.

    Three edges of a triangle measure one disagreement from three angles.
    Reporting each of them would put the same thing on the screen three times.
    """
    found = _triangle(
        _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("5000")),
        _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=Decimal("0")),
        _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=Decimal("5000")),
    )
    signals = from_triangles([found])

    assert len(signals) == 1
    assert signals[0].origin is SignalOrigin.CROSS_DOCUMENT_OBSERVATION
    assert signals[0].key == "xdoc:SALES:odd-RETURN"


def test_the_amount_is_the_widest_edge_not_the_sum():
    """Adding the edges would report roughly twice the money at stake."""
    found = _triangle(
        _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("5000")),
        _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=Decimal("0")),
        _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=Decimal("5000")),
    )
    (signal,) = from_triangles([found])
    assert signal.amount == Decimal("5000")


def test_an_incomplete_triangle_still_reports_the_edge_it_could_draw():
    """It cannot say which side is wrong, and it says so rather than implying it."""
    found = _triangle(
        _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("5000")),
        _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=None, blocked="no e-invoice extract"),
        _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=None, blocked="no e-invoice extract"),
    )
    (signal,) = from_triangles([found])

    assert signal.key == "xdoc:SALES:REGISTER-RETURN"
    assert signal.severity is Severity.MEDIUM


def test_sources_that_agree_raise_nothing():
    found = _triangle(
        _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("0")),
        _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=Decimal("0")),
        _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=Decimal("0")),
    )
    assert from_triangles([found]) == []


# ------------------------------------------------------------- from a person
def test_an_auditor_needs_no_rule_behind_them():
    """An audit reaches things the rulebook does not look for.

    A platform with nowhere to put that pushes the auditor to force it into the
    nearest check that half fits.
    """
    signal = raised_by_auditor(statement="The Riyadh branch stopped invoicing in March.")
    assert signal.origin is SignalOrigin.AUDITOR_RAISED
    assert signal.key.startswith("auditor:")
    assert signal.refs == ()


def test_an_auditor_signal_does_not_claim_to_be_measured():
    assert raised_by_auditor(statement="Something looks wrong.").measured is False


def test_every_other_origin_stands_up_with_no_model_configured():
    """The property the split between the origins exists to preserve.

    The investigation degrades to fewer questions asked, never to questions
    asked without evidence.
    """
    computed = [
        *from_observations([_observation(RefKind.RULE), _observation(RefKind.RECON, "INPUT_VAT")]),
        *from_triangles(
            [
                _triangle(
                    _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("900")),
                    _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=None, blocked="absent"),
                    _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=None, blocked="absent"),
                )
            ]
        ),
    ]
    assert computed
    assert all(signal.measured for signal in computed)


# ---------------------------------------------------------------- gathering up
def test_duplicates_collapse_on_the_key():
    signals = collect(observations=[_observation(), _observation()])
    assert len(signals) == 1


def test_the_cross_document_reading_supersedes_the_reconciliation_beneath_it():
    """The stronger statement of the same disagreement wins.

    Both describe sales not agreeing; only one of them names which source is
    wrong, so showing both would be showing the weaker one for nothing.

    Sameness is the *cause* rather than the key, and that is the whole of the
    fix this test was rewritten for. Built on a matching key, this passed while
    the real screen showed one purchase gap three times - because a rule, a
    bridge and a triangle about one fact never shared a key and were never
    going to.
    """
    same_cause = Signal(
        origin=SignalOrigin.RECONCILIATION_DIFFERENCE,
        key="recon:SALES-something-else",
        statement="Sales did not reconcile.",
        cause=f"flag:{FLAG_OF_SIDE[ReconciliationSide.SALES]}",
    )
    found = _triangle(
        _leg(SourceKey.REGISTER, SourceKey.RETURN, vat=Decimal("5000")),
        _leg(SourceKey.REGISTER, SourceKey.E_INVOICE, vat=Decimal("0")),
        _leg(SourceKey.E_INVOICE, SourceKey.RETURN, vat=Decimal("5000")),
    )
    (signal,) = collect(triangles=[found], raised=[same_cause])
    assert signal.origin is SignalOrigin.CROSS_DOCUMENT_OBSERVATION


def test_the_worst_is_listed_first_and_ungraded_signals_sort_last():
    """An unknown severity at the top is where a naive ordering puts it."""
    signals = collect(
        observations=[
            _observation(key="LOW-1", severity=Severity.LOW),
            _observation(key="CRIT-1", severity=Severity.CRITICAL),
            _observation(key="NONE-1", severity=None),
            _observation(key="HIGH-1", severity=Severity.HIGH),
        ]
    )
    assert [signal.key for signal in signals] == [
        "rule:CRIT-1",
        "rule:HIGH-1",
        "rule:LOW-1",
        "rule:NONE-1",
    ]


def test_within_one_severity_the_larger_amount_comes_first():
    signals = collect(
        observations=[
            _observation(key="SMALL", detail={"vat_impact": "100.00"}),
            _observation(key="LARGE", detail={"vat_impact": "900000.00"}),
        ]
    )
    assert [signal.key for signal in signals] == ["rule:LARGE", "rule:SMALL"]


def test_collecting_nothing_is_not_an_error():
    assert collect() == []
