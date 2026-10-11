"""Three things the case file held and the AI layer could not see.

The snapshot is the only thing the AI layer reads, and until now it carried
what the rules, the probes and the reconciliations measured - and nothing about
the work an auditor actually does between rounds. So the assistant could say
what fired and not why anyone was still looking at it, could not say what had
been asked of the taxpayer or what they wrote back, and could not tell a
classification an auditor had agreed from one a model had proposed that
morning.

That last one is the dangerous absence. Readings sit behind a confirm gate
because a model's reading of four thousand narratives driving a Critical-level
comparison unreviewed is the thing every other gate on this platform exists to
prevent, and an assistant reporting a proposal as the answer would be that gate
not existing.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.ai import context as case_context
from app.ai.context import Basis, RefKind
from app.investigation.enums import (
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    EvidenceGrade,
    HypothesisState,
    Priority,
    SignalOrigin,
)
from app.investigation.models import (
    Correspondence,
    CorrespondenceAskReading,
    CorrespondenceReplyReading,
    Hypothesis,
)
from app.models import AuditCase, Taxpayer

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def case(session) -> AuditCase:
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
        case_number="VAT-2026-09400",
        taxpayer_id=taxpayer.id,
        creation_reason="Risk selection",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


async def _hypothesis(session, case: AuditCase, **kwargs) -> Hypothesis:
    record = Hypothesis(
        case_id=case.id,
        origin=SignalOrigin.DETERMINISTIC_EXCEPTION,
        signal_key="rule:PR-BLK-001",
        signal_statement="Sixty purchase lines describe expenditure whose input tax may be blocked.",
        signal_detail={"amount_affected": "674530.00", "records_affected": "60"},
        statement="The blocked expenditure is staff hospitality recovered in full.",
        prediction="The supplier names will be restaurants and event companies.",
        state=HypothesisState.TESTING,
        state_reason="Waiting on the invoices behind the twelve largest lines.",
        evidence_grade=EvidenceGrade.UNTESTED,
        grade_reason="Nothing has been tested against source documents yet.",
        would_settle_it=["PURCHASE_INVOICE"],
        amount_at_stake=Decimal("674530.00"),
        priority=Priority.HIGH,
        priority_reason="The largest single population still unexplained.",
        opened_round=1,
    )
    for key, value in kwargs.items():
        setattr(record, key, value)
    session.add(record)
    await session.flush()
    return record


async def _letter(session, case: AuditCase, **kwargs) -> Correspondence:
    record = Correspondence(
        case_id=case.id,
        kind=CorrespondenceType.INFORMATION_REQUEST,
        status=CorrespondenceStatus.SENT,
        origin=CorrespondenceOrigin.RECORDED,
        recipient="finance@example.com",
        sent_at=datetime(2026, 2, 3, 9, 0, tzinfo=UTC),
        subject="VAT audit - documents required",
        body="Please provide the purchase register and the bank statements.",
        round_number=1,
    )
    for key, value in kwargs.items():
        setattr(record, key, value)
    session.add(record)
    await session.flush()
    return record


class TestWhyThisQuestionIsStillOpen:
    """A hypothesis is a question, not a measurement.

    It travels beside the observations rather than among them because it has a
    state where they have a value, most of them close having found nothing, and
    ``anomalous`` on one would be a claim about the taxpayer that no rule made.
    """

    async def test_the_question_and_the_reason_it_has_not_closed_both_arrive(self, session, case):
        await _hypothesis(session, case)

        snapshot = await case_context.build(session, case.id)

        assert snapshot is not None
        (question,) = snapshot.hypotheses
        assert question.state == "TESTING"
        assert question.state_reason == "Waiting on the invoices behind the twelve largest lines."
        assert question.evidence_grade == "UNTESTED"
        assert [kind.value for kind in question.would_settle_it] == ["PURCHASE_INVOICE"]

    async def test_it_is_citable_and_carries_no_round(self, session, case):
        """A hypothesis outlives the round that opened it.

        A rule gives a different number next round and its reference says which
        round it means. The same question asked in round 3 and still open in
        round 4 is one question, and a reference that moved would break every
        citation of it.
        """
        await _hypothesis(session, case)

        snapshot = await case_context.build(session, case.id)

        assert "hypothesis:rule:PR-BLK-001" in snapshot.known_refs()

    async def test_what_is_at_stake_is_quotable_and_not_quotable_as_tax(self, session, case):
        """The failure this whole phase turns on.

        674,530.00 is the purchase value the rule reported, not the VAT on it,
        and nothing about the number says which. Quoting it as tax overstates
        the exposure roughly sixfold in a sentence where every digit checks out.
        """
        await _hypothesis(session, case)

        snapshot = await case_context.build(session, case.id)

        (question,) = snapshot.hypotheses
        assert question.basis is Basis.UNSTATED
        assert "674530.00" in snapshot.numbers()
        assert snapshot.bases()["674530.00"] == frozenset({Basis.UNSTATED})
        assert question.as_dict()["measures"] == "UNSTATED"

    async def test_a_vat_impact_behind_the_signal_is_carried_through_as_tax(self, session, case):
        await _hypothesis(
            session,
            case,
            signal_detail={"amount_affected": "674530.00", "vat_impact": "101179.50"},
            amount_at_stake=Decimal("101179.50"),
        )

        snapshot = await case_context.build(session, case.id)

        (question,) = snapshot.hypotheses
        assert question.basis is Basis.TAX
        assert snapshot.bases()["101179.50"] == frozenset({Basis.TAX})

    async def test_a_settled_question_is_carried_rather_than_dropped(self, session, case):
        """ "We looked at that and it was the cancelled contract" is the most
        useful answer an assistant can give.

        Dropping closed questions would leave it re-raising work the
        investigation has already done, which is how an assistant becomes noise.
        """
        await _hypothesis(
            session,
            case,
            state=HypothesisState.REFUTED,
            state_reason="The twelve invoices are subcontracted site works, not hospitality.",
            settled_at=datetime(2026, 3, 1, tzinfo=UTC),
            settled_by="A. Auditor",
        )

        snapshot = await case_context.build(session, case.id)

        (question,) = snapshot.hypotheses
        assert question.settled
        assert question.state == "REFUTED"
        assert "subcontracted site works" in question.state_reason


class TestWhatHasPassedBetweenUs:
    async def test_a_sent_letter_reaches_the_snapshot_and_a_draft_does_not(self, session, case):
        """A draft is a proposal nobody sent.

        An assistant telling an auditor the taxpayer has been asked for
        something on the strength of one would be reporting an event that did
        not happen.
        """
        await _letter(session, case)
        await _letter(
            session,
            case,
            status=CorrespondenceStatus.DRAFT,
            sent_at=None,
            subject="Follow-up - not yet sent",
        )

        snapshot = await case_context.build(session, case.id)

        (letter,) = snapshot.letters
        assert letter.subject == "VAT audit - documents required"
        assert not letter.inbound

    async def test_the_taxpayers_reply_arrives_as_what_they_answered(self, session, case):
        reply = await _letter(
            session,
            case,
            kind=CorrespondenceType.TAXPAYER_REPLY,
            subject="RE: VAT audit - documents required",
            body="The branch has no separate bank statements. The Q3 movement is a cancelled contract.",
        )
        session.add(
            CorrespondenceReplyReading(
                case_id=case.id,
                correspondence_id=reply.id,
                read=True,
                proposed_items=[{"ask": "Bank statements", "stance": "CANNOT_PROVIDE", "quote": "x"}],
                confirmed_items=[
                    {
                        "ask": "Bank statements for the branch",
                        "stance": "CANNOT_PROVIDE",
                        "quote": "The branch has no separate bank statements.",
                    }
                ],
                confirmed_notes=[{"note": "The Q3 movement is a cancelled contract.", "quote": "..."}],
                confirmed_by="A. Auditor",
                confirmed_at=datetime(2026, 2, 20, tzinfo=UTC),
            )
        )
        await session.flush()

        snapshot = await case_context.build(session, case.id)

        (letter,) = snapshot.letters
        assert letter.inbound
        (point,) = letter.answered
        assert point.stance == "CANNOT_PROVIDE"
        assert point.quote == "The branch has no separate bank statements."
        assert letter.notes == ("The Q3 movement is a cancelled contract.",)
        assert not letter.read_unconfirmed

    async def test_an_unconfirmed_reading_is_reported_as_one_and_never_used(self, session, case):
        """The same rule the completeness comparison follows.

        A model's reading of an email is a proposal. Carrying it silently would
        put an ask list nobody agreed in front of an auditor as though it were
        the record of what was asked.
        """
        letter = await _letter(session, case)
        session.add(
            CorrespondenceAskReading(
                case_id=case.id,
                correspondence_id=letter.id,
                read=True,
                proposed_items=[{"what": "Bank statements", "quote": "...", "document_kind": "BANK"}],
                confirmed_items=None,
            )
        )
        await session.flush()

        snapshot = await case_context.build(session, case.id)

        (found,) = snapshot.letters
        assert found.asked == ()
        assert found.read_unconfirmed
        assert found.as_dict()["reading_not_confirmed"] is True

    async def test_a_confirmed_ask_is_what_the_letter_asked_for(self, session, case):
        letter = await _letter(session, case)
        session.add(
            CorrespondenceAskReading(
                case_id=case.id,
                correspondence_id=letter.id,
                read=True,
                proposed_items=[{"what": "Bank statements", "quote": "...", "document_kind": "BANK"}],
                confirmed_items=[
                    {"what": "Bank statements for every account", "quote": "...", "document_kind": "BANK"}
                ],
                confirmed_by="A. Auditor",
                confirmed_at=datetime(2026, 2, 5, tzinfo=UTC),
            )
        )
        await session.flush()

        snapshot = await case_context.build(session, case.id)

        (found,) = snapshot.letters
        assert found.asked == ("Bank statements for every account",)
        assert not found.read_unconfirmed


class TestAReadingIsAProposalUntilSomebodyAgreesIt:
    async def test_counting_them_is_asked_for_rather_than_paid_for_by_everyone(self, session, case):
        """Not gathered is a different fact from nothing outstanding.

        Counting readings reads the registers the questions are put to, which
        costs an order of magnitude more than the rest of the snapshot, so the
        investigator does not pay for what it never reads. The distinction is
        kept rather than flattened: an empty list of reading questions in a
        prompt says every question is settled, and that is the false pass the
        engine exists to refuse.
        """
        without = await case_context.build(session, case.id)
        assert without.readings is None
        assert "readings" not in without.as_prompt_dict()

        got = await case_context.build(session, case.id, readings=True)
        assert got.readings is not None
        assert got.as_prompt_dict()["readings"]

    async def test_every_reading_question_reaches_the_snapshot(self, session, case):
        """Whether or not this case holds the population to ask it of.

        A question dropped because its document is missing is a check nobody
        can see was not run, which is the false pass the engine exists to
        refuse. So it arrives saying what would buy it.
        """
        snapshot = await case_context.build(session, case.id, readings=True)

        assert snapshot.readings
        for reading in snapshot.readings:
            assert not reading.available
            assert reading.unavailable_reason
            assert not reading.settled

    async def test_the_same_question_of_two_populations_gets_two_references(self, session, case):
        """Three rules ask whether input tax is restricted, of three populations.

        The purchase register and the imports under each of the two regimes -
        one question key across all three, so the key alone does not separate
        them, and rules 15 and 16 put two questions to the same register, so the
        population alone does not either. A single reference for two of them
        would merge populations with different answers and different counts
        behind one number.
        """
        snapshot = await case_context.build(session, case.id, readings=True)

        refs = [str(reading.ref) for reading in snapshot.readings]
        assert len(refs) == len(set(refs))
        assert "reading:15.PR-BLK.PURCHASES" in refs
        assert "reading:24.PR-BLK.IMPORTS_VAT_PAID" in refs
        assert "reading:26.PR-BLK.IMPORTS_VAT_DEFERRED" in refs

    async def test_a_question_with_no_population_of_its_own_is_named_by_its_rule(self, session, case):
        """Rule 22's two questions are put to a population derived inside their
        own service rather than read off a document, so there is no population
        to name and the rule and question are the whole identity."""
        snapshot = await case_context.build(session, case.id, readings=True)

        refs = [str(reading.ref) for reading in snapshot.readings]
        assert "reading:22.RULE-22" in refs
        assert "reading:22.RULE-22-CP" in refs

    async def test_a_reading_is_citable(self, session, case):
        snapshot = await case_context.build(session, case.id, readings=True)

        assert "reading:22.RULE-22" in snapshot.known_refs()

    async def test_it_says_which_rule_agreeing_it_would_settle(self, session, case):
        snapshot = await case_context.build(session, case.id, readings=True)

        deposits = next(r for r in snapshot.readings if str(r.ref) == "reading:22.RULE-22")
        assert "Reconciliation" in deposits.feeds
        assert deposits.asking

    async def test_the_wordings_themselves_are_not_in_the_snapshot(self, session, case):
        """A register's distinct descriptions are closer to rows than to
        results, and rows are asked for through a tool that bounds them and
        records the call."""
        snapshot = await case_context.build(session, case.id, readings=True)

        payload = snapshot.as_prompt_dict()
        for reading in payload["readings"]:
            assert "wordings" not in reading
            assert set(reading) >= {"confirmed_by_auditor", "awaiting_the_auditor", "settled"}

    async def test_the_tool_that_opens_them_says_who_agreed_each_one(self, session, case):
        """The reason it is worth a tool at all.

        An answer that reported a model's proposal as the reason a deposit was
        excluded from the comparison would be the confirm gate not existing.
        """
        from app.ai.tools import Capability, ToolContext, invoke

        ctx = ToolContext(session=session, case_id=case.id)
        call = await invoke(
            ctx,
            Capability.CHAT,
            "reading_answers",
            {"rule_number": "22", "question_key": "RULE-22"},
        )

        assert call.ok, call.error
        assert call.result["asking"]
        assert call.result["returned"] == 0
        assert "confirmed_by_auditor" not in call.result

    async def test_the_tool_refuses_a_question_the_rule_does_not_ask(self, session, case):
        from app.ai.tools import Capability, ToolContext, invoke

        ctx = ToolContext(session=session, case_id=case.id)
        call = await invoke(
            ctx,
            Capability.CHAT,
            "reading_answers",
            {"rule_number": "22", "question_key": "PR-BLK"},
        )

        assert not call.ok
        assert "22" in call.error

    async def test_nothing_that_drafts_a_letter_can_open_a_reading(self, session, case):
        """A drafter that can look up a figure is a drafter that can put a
        different figure in a letter than the one the finding was decided on."""
        from app.ai.tools import Capability, tools_for

        assert tools_for(Capability.DRAFTING) == ()
        assert "reading_answers" in {tool.name for tool in tools_for(Capability.CHAT)}


class TestTheCopilotAsksForAllThree:
    """The flag defaults off, so the one capability that needs readings has to
    say so - and a change that stopped it asking would take them away silently,
    leaving the assistant unable to tell an agreed classification from a
    proposal without anything looking broken."""

    async def test_the_panel_that_answers_questions_gets_the_readings(self, session, case):
        from app.investigation import chat_service

        view = await chat_service.view(session, case.id)

        assert view is not None

    async def test_and_it_asks_for_them_rather_than_taking_the_default(self):
        import inspect

        from app.investigation import chat_service

        source = inspect.getsource(chat_service)
        assert source.count("case_context.build(") == source.count("readings=True")


class TestTheSnapshotStaysAboutThisCase:
    async def test_the_three_sources_reach_the_prompt_payload(self, session, case):
        await _hypothesis(session, case)
        await _letter(session, case)

        snapshot = await case_context.build(session, case.id, readings=True)
        payload = snapshot.as_prompt_dict()

        assert len(payload["open_questions"]) == 1
        assert len(payload["correspondence"]) == 1
        assert payload["readings"]

    async def test_another_cases_work_does_not_leak_in(self, session, case):
        other = AuditCase(
            case_number="VAT-2026-09401",
            taxpayer_id=case.taxpayer_id,
            creation_reason="Risk selection",
            tax_period_from=date(2025, 1, 1),
            tax_period_to=date(2025, 3, 31),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(other)
        await session.flush()
        await _hypothesis(session, other)
        await _letter(session, other)

        snapshot = await case_context.build(session, case.id)

        assert snapshot.hypotheses == ()
        assert snapshot.letters == ()

    async def test_a_missing_case_is_still_nothing(self, session):
        assert await case_context.build(session, uuid.uuid4()) is None


class TestTheVocabularyStaysClosed:
    async def test_every_new_reference_kind_parses_back(self):
        from app.ai.context import EvidenceRef

        for kind in (RefKind.HYPOTHESIS, RefKind.LETTER, RefKind.READING):
            parsed = EvidenceRef.parse(f"{kind.value}:SOME-KEY")
            assert parsed is not None
            assert parsed.kind is kind
