"""The thing that runs the investigation, and refuses to reason.

Two properties carry this module and both are testable without a model, which
is the point: what the coordinator does is arranged so that the parts that
matter do not depend on what came back from a prompt.

    the questions are opened deterministically   arithmetic raises them, and a
                                                 case with no model configured
                                                 still has every one on file
    the verdict is a comparison, not a reading   the direction was committed to
                                                 before the probe ran, so the
                                                 outcome is two enums matching
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.ai.tools import ToolCall
from app.investigation import coordinator
from app.investigation.enums import HypothesisState, SignalOrigin
from app.investigation.hypothesis import Move, advance
from app.investigation.models import Hypothesis
from app.investigation.signals import Signal
from app.models import AuditCase, Taxpayer


@pytest.fixture
async def case(session):
    """A case with nothing on it. Every test here works on the hypotheses."""
    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    record = AuditCase(
        case_number="VAT-2026-09100",
        taxpayer_id=taxpayer.id,
        creation_reason="Coordinator test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


def _signal(key: str = "rule:SR-014", **kw) -> Signal:
    return Signal(
        origin=kw.pop("origin", SignalOrigin.DETERMINISTIC_EXCEPTION),
        key=key,
        statement=kw.pop("statement", "18 zero-rated lines carry no export evidence."),
        refs=kw.pop("refs", ("rule:SR-014@r1",)),
        amount=kw.pop("amount", Decimal("45000.00")),
        **kw,
    )


def _ok(status: str, **extra) -> ToolCall:
    return ToolCall(
        tool="run_probe",
        arguments={},
        ok=True,
        result={"status": status, "summary": "Measured.", "key": "p-1", **extra},
    )


# ------------------------------------------------------------- the verdict
class TestTheVerdict:
    """Whether a test settled anything, decided by comparing two enum values."""

    def test_the_direction_stated_in_advance_decides_it(self):
        state, _ = coordinator._decide(expect="FLAGGED", call=_ok("FLAGGED"), alternative="")
        assert state is HypothesisState.SUPPORTED

    def test_the_other_direction_refutes(self):
        state, _ = coordinator._decide(expect="FLAGGED", call=_ok("WITHIN"), alternative="")
        assert state is HypothesisState.REFUTED

    def test_a_hypothesis_predicting_the_absence_works_the_same_way(self):
        """WITHIN as the prediction is as legitimate as FLAGGED.

        "If this is an ordinary trading pattern the concentration will stay
        inside the band" is a real hypothesis, and a design that could only
        express the flagging direction would quietly exclude every explanation
        that predicts nothing unusual.
        """
        state, _ = coordinator._decide(expect="WITHIN", call=_ok("WITHIN"), alternative="")
        assert state is HypothesisState.SUPPORTED

    def test_no_probe_at_all_is_unresolved(self):
        state, reason = coordinator._decide(expect="FLAGGED", call=None, alternative="")
        assert state is HypothesisState.UNRESOLVED
        assert "No test could be expressed" in reason

    def test_a_probe_that_could_not_run_says_why(self):
        state, reason = coordinator._decide(
            expect="FLAGGED",
            call=_ok("NOT_RUN", skipped_reason="the register carries no treatment column"),
            alternative="",
        )
        assert state is HypothesisState.UNRESOLVED
        assert "treatment column" in reason

    def test_a_probe_with_no_threshold_cannot_decide_anything(self):
        """A figure with nothing to judge it against distinguishes nothing.

        This is the case that would otherwise read as a pass: the probe ran,
        it returned a number, and reporting that as support would be treating
        "we measured something" as "we established something".
        """
        state, reason = coordinator._decide(expect="FLAGGED", call=_ok("MEASURED"), alternative="")
        assert state is HypothesisState.UNRESOLVED
        assert "no threshold" in reason

    def test_a_direction_never_stated_cannot_be_read_either_way(self):
        state, reason = coordinator._decide(expect="", call=_ok("FLAGGED"), alternative="")
        assert state is HypothesisState.UNRESOLVED
        assert "no direction was stated" in reason

    def test_a_tool_that_refused_is_not_a_test_that_found_nothing(self):
        state, reason = coordinator._decide(
            expect="FLAGGED",
            call=ToolCall(tool="run_probe", arguments={}, ok=False, error="unusable threshold"),
            alternative="",
        )
        assert state is HypothesisState.UNRESOLVED
        assert "unusable threshold" in reason

    def test_an_unexcluded_alternative_is_carried_into_the_reason(self):
        """It does not change the verdict; it changes what the reader is told.

        The probe settles what happened. That an ordinary explanation survives
        is a separate fact, and it belongs in front of the auditor rather than
        only in the evidence grade.
        """
        _, reason = coordinator._decide(
            expect="FLAGGED",
            call=_ok("FLAGGED"),
            alternative="the supplier bills quarterly in advance",
        )
        assert "quarterly in advance" in reason


# --------------------------------------------------- what a measurement is
class TestMeasurements:
    def test_a_probe_that_did_not_run_is_not_a_measurement(self):
        (measurement,) = coordinator._measurements(_ok("NOT_RUN", skipped_reason="no column"))
        assert measurement.ran is False
        assert "no column" in measurement.error

    def test_a_probe_that_ran_is(self):
        (measurement,) = coordinator._measurements(_ok("FLAGGED"))
        assert measurement.ran is True

    def test_no_call_produces_no_measurement(self):
        assert coordinator._measurements(None) == ()

    def test_the_gate_cannot_be_satisfied_by_a_probe_that_failed(self):
        """The two halves joined up: the failure mode, end to end."""
        from types import SimpleNamespace

        record = SimpleNamespace(
            state=HypothesisState.TESTING,
            state_reason="",
            history=[],
            updated_at=None,
            settled_at=None,
            settled_by="",
        )
        tests = coordinator._measurements(_ok("NOT_RUN", skipped_reason="no column"))
        verdict = advance(record, Move(HypothesisState.SUPPORTED, "it holds", tests=tests))

        assert verdict.refused
        assert record.state is HypothesisState.TESTING


# ------------------------------------------------------ opening the questions
@pytest.mark.asyncio
class TestOpeningQuestions:
    """Deterministic, and first. No model is involved in any of this."""

    async def test_a_signal_opens_a_hypothesis(self, session, case):
        opened = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        assert len(opened) == 1
        assert opened[0].state is HypothesisState.PROPOSED
        assert opened[0].origin is SignalOrigin.DETERMINISTIC_EXCEPTION
        assert opened[0].amount_at_stake == Decimal("45000.00")

    async def test_the_same_signal_twice_does_not_open_two(self, session, case):
        """A rule that fires again in round 2 is the same question.

        A second row would present one question as two and lose everything the
        first had established about it.
        """
        await coordinator.open_from_signals(session, case_id=case.id, round_=None, signals=[_signal()])
        second = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        assert second == []

        rows = (
            (await session.execute(select(Hypothesis).where(Hypothesis.case_id == case.id))).scalars().all()
        )
        assert len(rows) == 1

    async def test_a_repeat_signal_refreshes_the_figure_but_not_the_state(self, session, case):
        """The number moves when a corrected register arrives; the state is the
        gate's or the auditor's and nothing else may touch it."""
        (record,) = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        advance(record, Move(HypothesisState.UNRESOLVED, "nothing could test it"))
        await session.flush()

        await coordinator.open_from_signals(
            session,
            case_id=case.id,
            round_=None,
            signals=[_signal(statement="12 zero-rated lines now.", amount=Decimal("30000.00"))],
        )
        await session.refresh(record)

        assert record.amount_at_stake == Decimal("30000.00")
        assert record.signal_statement == "12 zero-rated lines now."
        assert record.state is HypothesisState.UNRESOLVED

    async def test_an_auditor_signal_says_so_in_its_own_reason(self, session, case):
        (record,) = await coordinator.open_from_signals(
            session,
            case_id=case.id,
            round_=None,
            signals=[
                _signal(
                    key="auditor:branch-stopped-invoicing",
                    origin=SignalOrigin.AUDITOR_RAISED,
                    amount=None,
                )
            ],
        )
        assert record.state_reason == "Raised by the auditor."

    async def test_several_signals_open_several_questions(self, session, case):
        opened = await coordinator.open_from_signals(
            session,
            case_id=case.id,
            round_=None,
            signals=[_signal("rule:SR-014"), _signal("rule:PR-007"), _signal("recon:INPUT_VAT")],
        )
        assert len(opened) == 3

    async def test_opening_needs_no_model_and_no_round(self, session, case):
        """The property the whole arrangement exists to preserve.

        A deployment with no model configured still records every question the
        arithmetic raised, with its evidence, in a state that says plainly that
        nothing has been asked of it.
        """
        (record,) = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        assert record.round_id is None
        assert record.state is HypothesisState.PROPOSED
        assert "Nothing has been asked of it yet" in record.state_reason


# ------------------------------------------------------------------ the queue
@pytest.mark.asyncio
class TestWhatGetsWorked:
    async def test_a_settled_question_is_not_reworked(self, session, case):
        """Re-raising something a person has ruled on is how an assistant
        becomes noise."""
        (record,) = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        advance(
            record,
            Move(HypothesisState.DISMISSED, "not an issue", actor="A. Auditor", by_auditor=True),
        )
        await session.flush()

        queue = await coordinator._worth_working(session, case.id, limit=6)
        assert queue == []

    async def test_a_question_stranded_mid_test_is_picked_up_again(self, session, case):
        """A pass that died part-way leaves TESTING behind. Skipping it would
        strand the question forever."""
        (record,) = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        advance(record, Move(HypothesisState.TESTING, "running it"))
        await session.flush()

        queue = await coordinator._worth_working(session, case.id, limit=6)
        assert [row.id for row in queue] == [record.id]

    async def test_a_tested_question_is_not_retested_against_unchanged_data(self, session, case):
        (record,) = await coordinator.open_from_signals(
            session, case_id=case.id, round_=None, signals=[_signal()]
        )
        advance(record, Move(HypothesisState.UNRESOLVED, "nothing could test it"))
        await session.flush()

        assert await coordinator._worth_working(session, case.id, limit=6) == []

    async def test_the_queue_is_capped(self, session, case):
        """A case with forty signals cannot silently become two hundred calls."""
        await coordinator.open_from_signals(
            session,
            case_id=case.id,
            round_=None,
            signals=[_signal(f"rule:R-{index:03d}") for index in range(20)],
        )
        assert len(await coordinator._worth_working(session, case.id, limit=6)) == 6

    async def test_the_cap_keeps_the_worst_and_not_the_first(self, session, case):
        """ "Worst first" was the docstring's claim and not the code's: the rows
        came back in whatever order the database chose, and on a case with
        more open questions than the cap, which ones got worked was that
        order."""
        from app.investigation.enums import Priority

        records = await coordinator.open_from_signals(
            session,
            case_id=case.id,
            round_=None,
            signals=[_signal(f"rule:R-{index:03d}") for index in range(20)],
        )
        for record in records:
            record.priority = Priority.LOW
        worst = records[-3:]
        for record in worst:
            record.priority = Priority.CRITICAL
        await session.flush()

        queue = await coordinator._worth_working(session, case.id, limit=3)
        assert {row.id for row in queue} == {row.id for row in worst}


def test_among_equals_the_longest_waiting_goes_first():
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from app.investigation.enums import Priority

    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        SimpleNamespace(id="low-old", priority=Priority.LOW, created_at=start, amount_at_stake=None),
        SimpleNamespace(
            id="critical-new",
            priority=Priority.CRITICAL,
            created_at=start + timedelta(hours=2),
            amount_at_stake=None,
        ),
        SimpleNamespace(id="unranked", priority=None, created_at=start, amount_at_stake=None),
        SimpleNamespace(
            id="critical-old",
            priority=Priority.CRITICAL,
            created_at=start + timedelta(hours=1),
            amount_at_stake=None,
        ),
    ]
    ordered = [row.id for row in sorted(rows, key=coordinator._urgency)]
    assert ordered == ["critical-old", "critical-new", "low-old", "unranked"]


def test_among_questions_nothing_has_ranked_the_most_at_stake_goes_first():
    """A first round: no question has a priority yet, and every one was opened
    in the same transaction, so priority and opening time all tie. Which six
    were worked was the order the database returned them in."""
    from datetime import UTC, datetime
    from decimal import Decimal
    from types import SimpleNamespace

    same = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        SimpleNamespace(id="nothing-at-stake", priority=None, created_at=same, amount_at_stake=None),
        SimpleNamespace(id="large", priority=None, created_at=same, amount_at_stake=Decimal("368543500.00")),
        SimpleNamespace(id="small", priority=None, created_at=same, amount_at_stake=Decimal("383.25")),
    ]
    ordered = [row.id for row in sorted(rows, key=coordinator._urgency)]
    assert ordered == ["large", "small", "nothing-at-stake"]


# ---------------------------------------------------------------- the parsing
class TestReadingWhatCameBack:
    def test_only_real_document_kinds_survive(self):
        """Prose in this field populates nothing, so it is dropped rather than
        kept as something that looks actionable and is not."""
        kinds = coordinator._document_kinds(["PURCHASE_INVOICE", "a signed contract", "CUSTOMS_EXPORT"])
        assert kinds == ("PURCHASE_INVOICE", "CUSTOMS_EXPORT")

    def test_duplicates_collapse(self):
        assert coordinator._document_kinds(["BANK_STATEMENT", "BANK_STATEMENT"]) == ("BANK_STATEMENT",)

    def test_an_unexcluded_alternative_is_only_unexcluded_when_it_is(self):
        assert coordinator._unexcluded({"alternative_explanation": "advance billing"})
        assert not coordinator._unexcluded(
            {"alternative_explanation": "advance billing", "excluded_by_evidence": True}
        )
        assert not coordinator._unexcluded({})


# ------------------------------------------------------------- the specialists
def test_each_specialist_resolves_to_its_own_model_role():
    """They are prompt-bound task modes on roles the adapter already resolves.

    Reading is bound to DOCUMENT_ANALYSIS and reasoning to AUDIT_REASONING on
    purpose: a deployment can put a cheap long-context model on the first and
    keep its strongest on the second.
    """
    from app.investigation.enums import SpecialistRole
    from app.llm import ModelRole

    assert coordinator._role_for(SpecialistRole.EVIDENCE_REVIEWER) is ModelRole.DOCUMENT_ANALYSIS
    assert coordinator._role_for(SpecialistRole.INVESTIGATOR) is ModelRole.AUDIT_REASONING
    # Split out so the argument against a finding can be priced apart from
    # the finding - and so a deployment choosing a lighter model for it has
    # to choose that, rather than getting it by moving the reasoning.
    assert coordinator._role_for(SpecialistRole.CHALLENGER) is ModelRole.CHALLENGE
    assert coordinator._role_for(SpecialistRole.VAT_LAWYER) is ModelRole.RAG_GENERATION


def test_every_specialist_has_a_role():
    from app.investigation.enums import SpecialistRole

    for specialist in SpecialistRole:
        assert coordinator._role_for(specialist) is not None


def test_the_probe_vocabulary_is_rendered_from_the_engines_own_enums():
    """Offered vocabulary that drifts from what will parse produces probes the
    engine rejects, which reads to a model as its question being wrong."""
    from app.probes.spec import ProbeField, ProbeShape

    assert coordinator.VOCABULARY["shapes"] == [shape.value for shape in ProbeShape]
    assert coordinator.VOCABULARY["fields"] == [field.value for field in ProbeField]
