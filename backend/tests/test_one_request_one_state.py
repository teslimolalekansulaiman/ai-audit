"""A request raised from a group, and the single approval state behind it.

The brief is explicit: there must not be two independent approval states for the
same request. So there is one row. The request lives in the central evidence
plan - the same table the round's own proposals live in, consolidated by the
same pass, approved through the same route - and the group decision points at
it rather than copying anything about it.

Getting there needed a bug fixed first. An evidence request had to belong to a
flag state, and a request raised from a Readings group belongs to a population
under a rule. The code put it on whichever flag state the round happened to hold
first, which corrupted the trace the column exists for - and on a round holding
none it returned nothing at all, so an auditor pressed the button and the
platform did nothing and said nothing.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.domain.documents import DocumentKind
from app.investigation import group_decisions, group_store
from app.investigation.enums import (
    GroupDecision,
    ReadingSource,
    RecommendationOrigin,
    RecommendationStatus,
)
from app.investigation.models import EvidenceRecommendation
from app.investigation.reading_groups import Group, Kind, Member


async def with_a_round(session, case_id):
    """A case that has had a round, which is what an evidence request belongs to.

    The ordinary state of a case somebody is working: readings are settled and
    rounds are run. A case that has had neither is the subject of its own test
    below, because the answer there is a refusal rather than a silence.
    """
    from datetime import UTC, datetime

    from app.investigation.enums import RoundStatus, RoundTrigger
    from app.investigation.models import InvestigationRound

    when = datetime.now(UTC)
    round_ = InvestigationRound(
        case_id=uuid.UUID(str(case_id)),
        round_number=1,
        trigger=RoundTrigger.INITIAL,
        status=RoundStatus.COMPLETED,
        started_at=when,
        finished_at=when,
    )
    session.add(round_)
    await session.flush()
    return uuid.UUID(str(case_id))


def member(n, *, reference=""):
    return Member(
        row_id=uuid.UUID(int=n),
        source_kind=ReadingSource.REGISTER_ROW.value,
        reference=reference or f"INV-{n}",
        occurred_on=None,
        counterparty=f"Supplier {n}",
        description="catering",
        amount=Decimal("1000.00"),
        tax=Decimal("150.00"),
        wording_key="w",
    )


def group(*members, excluded=(), key="A50_HOSPITALITY"):
    from dataclasses import replace

    rows = tuple(
        replace(m, excluded_by_auditor=True, exclusion_reason="Contract obtained.")
        if m.row_id in excluded
        else m
        for m in members
    )
    return Group(
        key=key,
        label="Hospitality and catering of food and drink",
        kind=Kind.ENGAGED,
        members=rows,
        exception="unless a law in force in the Kingdom obliges the taxable person to provide...",
        citation="Implementing Regulations, Article 50(1)(b)",
    )


class TestTheRequestLandsInTheCentralPlan:
    async def test_asking_creates_exactly_one_recommendation(self, session, case_id):
        from sqlalchemy import select

        case = await with_a_round(session, case_id)
        held, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1), member(2)),
            decision=GroupDecision.REQUEST_INFORMATION,
            note="Obtaining the invoices.",
            actor="auditor@example.invalid",
            rule_number="15",
        )
        assert made is not None
        rows = (await session.execute(select(EvidenceRecommendation))).scalars().all()
        assert len(rows) == 1
        assert rows[0].origin is RecommendationOrigin.AUDITOR
        assert rows[0].status is RecommendationStatus.APPROVED
        assert held.recommendation_id == made.id

    async def test_it_works_on_a_round_with_no_flag_states(self, session, case_id):
        """The bug. A round that found nothing held no flag states, so the
        request was put on whichever one existed - and where none did, the call
        returned nothing and the auditor was told nothing."""
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        assert made is not None
        # And it does not borrow an unrelated finding's trace to do it.
        assert made.flag_state_id is None

    async def test_the_request_is_scoped_to_the_selected_rows(self, session, case_id):
        """Eighteen identified, one excluded: the letter asks about seventeen."""
        rows = [member(n) for n in range(1, 19)]
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(*rows, excluded={uuid.UUID(int=9)}),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        from sqlalchemy import select

        from app.investigation.models import RecommendationSample

        assert made.sample_count == 17
        assert "17 of 18 transaction(s)" in made.scope_note
        # Queried rather than read off the relationship: create_recommendation
        # expires it after replacing the rows, and touching it here would lazy
        # load outside the async context.
        references = (
            (
                await session.execute(
                    select(RecommendationSample.reference).where(
                        RecommendationSample.recommendation_id == made.id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(references) == 17
        assert "INV-9" not in references

    async def test_it_carries_where_it_came_from(self, session, case_id):
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1), member(2)),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        assert made.scope["reading_question"] == "PR-BLK"
        assert made.scope["reading_group"] == "A50_HOSPITALITY"
        assert made.scope["rule"] == "15"
        assert made.scope["citation"] == "Implementing Regulations, Article 50(1)(b)"
        assert (made.scope["identified"], made.scope["selected"]) == (2, 2)

    async def test_the_citation_reaches_the_scope_note(self, session, case_id):
        """The scope note is printed in the letter, so it carries the article
        and never the rule: "Rule 15" is the audit's working schedule, and the
        taxpayer is pointed to the law. The rule stays on the record's own
        scope, where the plan traces the request back to the population."""
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        assert "Rule 15" not in made.scope_note
        assert "Article 50(1)(b)" in made.scope_note
        assert made.scope["rule"] == "15"

    async def test_a_bank_group_asks_for_the_evidence_a_receipt_needs(self, session, case_id):
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "RULE-22",
            group(member(1), key="INTERNAL_TRANSFER"),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="22",
        )
        assert made.document_kind is DocumentKind.PAYMENT_EVIDENCE


class TestOneState:
    async def test_the_group_reads_the_requests_own_status(self, session, case_id):
        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        state = await group_decisions.state_of(session, case, "PR-BLK")
        assert state["A50_HOSPITALITY"]["request_status"] == RecommendationStatus.APPROVED.value

        # Rejected from the central plan; the group says so without being told.
        made.status = RecommendationStatus.REJECTED
        await session.flush()
        state = await group_decisions.state_of(session, case, "PR-BLK")
        assert state["A50_HOSPITALITY"]["request_status"] == RecommendationStatus.REJECTED.value

    async def test_a_request_deleted_centrally_shows_as_withdrawn(self, session, case_id):
        """Not as nothing. The decision that raised it still stands, and
        somebody should see the two disagree."""
        from app.investigation.service import delete_recommendation

        case = await with_a_round(session, case_id)
        _, made = await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        await delete_recommendation(session, made.id)
        state = await group_decisions.state_of(session, case, "PR-BLK")
        assert state["A50_HOSPITALITY"]["request_withdrawn"] is True

    async def test_asking_again_replaces_the_first_request(self, session, case_id):
        """Two letters about one population is what this prevents."""
        from sqlalchemy import select

        case = await with_a_round(session, case_id)
        rows = [member(n) for n in range(1, 4)]
        await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(*rows),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(*rows, excluded={uuid.UUID(int=2)}),
            decision=GroupDecision.REQUEST_INFORMATION,
            rule_number="15",
        )
        live = [
            r
            for r in (await session.execute(select(EvidenceRecommendation))).scalars().all()
            if r.status is not RecommendationStatus.REJECTED
        ]
        assert len(live) == 1
        assert live[0].sample_count == 2


class TestTheOtherTwoDecisions:
    async def test_confirming_a_finding_raises_no_request(self, session, case_id):
        from sqlalchemy import select

        _, made = await group_decisions.decide(
            session,
            uuid.UUID(str(case_id)),
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.CONFIRM_FINDING,
            note="Disallowed.",
            rule_number="15",
        )
        assert made is None
        assert (await session.execute(select(EvidenceRecommendation))).scalars().all() == []

    async def test_disregarding_is_recorded_rather_than_silent(self, session, case_id):
        """Deciding not to pursue a population is a decision somebody will read."""
        case = uuid.UUID(str(case_id))
        await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.DISREGARD,
            note="Explained by the contract.",
            rule_number="15",
        )
        held = await group_store.decisions_for(session, case, "PR-BLK")
        assert held["A50_HOSPITALITY"].decision is GroupDecision.DISREGARD
        assert held["A50_HOSPITALITY"].note == "Explained by the contract."

    async def test_the_three_counts_reach_the_timeline(self, session, case_id):
        from sqlalchemy import select

        from app.investigation.models import InvestigationEvent

        case = uuid.UUID(str(case_id))
        rows = [member(n) for n in range(1, 19)]
        await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(*rows, excluded={uuid.UUID(int=9)}),
            decision=GroupDecision.CONFIRM_FINDING,
            note="Seventeen.",
            rule_number="15",
        )
        event = (
            await session.execute(
                select(InvestigationEvent).order_by(InvestigationEvent.occurred_at.desc()).limit(1)
            )
        ).scalar_one()
        assert event.detail["identified"] == "18"
        assert event.detail["selected"] == "17"
        assert event.detail["excluded"] == "1"


class TestACaseThatHasNotHadARound:
    """An evidence request belongs to a round, and a fresh case has had none."""

    async def test_asking_is_refused_and_records_nothing(self, session, case_id):
        """The alternative is worse than a refusal: a decision saying
        "information requested" with no request behind it means the auditor
        believes they have asked, the taxpayer is never written to, and the
        screen agrees with them."""
        import pytest
        from sqlalchemy import select

        case = uuid.UUID(str(case_id))
        with pytest.raises(group_decisions.NoRoundYet) as raised:
            await group_decisions.decide(
                session,
                case,
                "PR-BLK",
                group(member(1)),
                decision=GroupDecision.REQUEST_INFORMATION,
                rule_number="15",
            )
        assert "Run a round" in str(raised.value)
        assert "Nothing has been recorded" in str(raised.value)

        assert await group_store.decisions_for(session, case, "PR-BLK") == {}
        assert (await session.execute(select(EvidenceRecommendation))).scalars().all() == []

    async def test_the_other_two_decisions_do_not_need_one(self, session, case_id):
        """Confirming a finding and disregarding a group raise no request, so
        neither has anything to wait for."""
        case = uuid.UUID(str(case_id))
        await group_decisions.decide(
            session,
            case,
            "PR-BLK",
            group(member(1)),
            decision=GroupDecision.DISREGARD,
            note="Explained.",
            rule_number="15",
        )
        held = await group_store.decisions_for(session, case, "PR-BLK")
        assert held["A50_HOSPITALITY"].decision is GroupDecision.DISREGARD
