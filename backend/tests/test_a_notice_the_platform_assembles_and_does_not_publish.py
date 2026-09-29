"""The notice about a taxpayer that somebody else publishes.

At the end of the ladder the department publishes a notice. The platform
assembles it, and the line it does not cross is the whole point of this module.

Every letter elsewhere in the composer has framing a model may write - "if any
of the above has already been sent, please tell us when and we will trace it" is
courtesy, not a claim, so a generator has something to operate on that is not an
assertion about a person. A notice published about a named company has no
courtesy in it. Every sentence is an assertion, in public, so there is nothing
for a model to write that would not be a claim - and the fallback is silent by
design, which is right for a chase and indefensible where the wording of a
published allegation would otherwise depend on whether a model happened to
answer.

So: no FRAME blocks, no model call, and the sentence saying what the taxpayer is
said to have failed to do is the auditor's, required, and reproduced without a
word changed. What the platform contributes is the record - what was asked, what
went out, what is outstanding, and that somebody took a position on the silence
on a stated day - each of which is a line the taxpayer can check.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.ai import drafting
from app.domain.documents import DocumentKind
from app.investigation import correspondence as corr
from app.investigation import determination, notice
from app.investigation.enums import (
    CHASING_KINDS,
    CorrespondenceStatus,
    CorrespondenceType,
    NonResponseTreatment,
    PenaltyPosition,
    RequestItemStatus,
    RequestStatus,
)
from app.investigation.models import RequestItem, TaxpayerRequest

pytestmark = pytest.mark.anyio

CASE = corr.CaseHeader(
    case_number="VAT-2026-00001",
    taxpayer_name="Al Faisal Trading Est.",
    tax_period_from=date(2025, 1, 1),
    tax_period_to=date(2025, 3, 31),
    officer="A. Officer",
)

ALLEGATION = (
    "The taxpayer has failed to provide the records required for the audit of the period stated, "
    "despite the requests and reminders listed."
)


def compose(**overrides) -> corr.Draft:
    payload = {
        "allegation": ALLEGATION,
        "requests": [
            corr.NoticeRequest(
                request_number="R-001",
                sent_on=date(2025, 6, 1),
                items_asked=7,
                items_outstanding=5,
                letters=[
                    ("Reminder 1", date(2025, 6, 8)),
                    ("Escalation", date(2025, 6, 22)),
                    ("Escalation to the CEO", date(2025, 7, 2)),
                ],
            )
        ],
        "basis": [corr.NoticeBasis("R-001", date(2025, 7, 10), "A. Auditor")],
    }
    payload.update(overrides)
    return corr.compose_public_notice(CASE, **payload)


class TestNoModelWritesAWordOfIt:
    def test_every_block_is_an_assertion(self):
        """The FRAME/ASSERTION split is what licenses generation elsewhere. A
        notice has nothing on the frame side, so the licence does not arise."""
        draft = compose()
        assert draft.blocks
        assert [block.key for block in draft.blocks if not block.frozen] == []

    async def test_and_the_composer_declines_to_call_a_model_at_all(self):
        """Without the guard the call was still made and the answer discarded,
        which means the wording of a published allegation would have depended on
        whether a model replied."""

        class Never:
            def model_for(self, role):  # pragma: no cover - must never be reached
                raise AssertionError("A public notice must not reach a model.")

        composition = await drafting.compose(
            compose(),
            case_number=CASE.case_number,
            letter_type="Notice for publication",
            situation="Nothing has been provided.",
            llm=Never(),
        )
        assert composition.generated is False
        assert composition.fallback_reason == "This letter has no separable framing to write."

    async def test_an_ordinary_letter_still_has_framing_to_write(self):
        """The guard must narrow to the letter with nothing to rewrite, not to
        every letter. A reminder has both kinds of block and still qualifies."""
        reminder = corr.compose_reminder(
            CASE,
            [corr.ChaseLine(what="Sales register", reason=corr.ChaseReason.NOT_RECEIVED)],
            number=1,
        )
        assert [block.key for block in reminder.blocks if not block.frozen]


class TestTheAccusationIsTheAuditors:
    def test_it_is_reproduced_without_a_word_changed(self):
        assert ALLEGATION in compose().body

    def test_and_is_its_own_frozen_block(self):
        block = next(b for b in compose().blocks if b.key == "statement")
        assert block.text == ALLEGATION
        assert block.frozen

    @pytest.mark.parametrize("empty", ["", "   ", "\n\t "])
    def test_a_notice_without_one_is_refused(self, empty):
        """Not defaulted, not seeded, not composed around a blank. Whether a
        silence amounts to something worth publishing about a named company is a
        judgement, and the platform does not hold the pen."""
        with pytest.raises(ValueError, match="said to have failed"):
            compose(allegation=empty)

    def test_the_provenance_says_whose_the_characterisation_is(self):
        """Stated rather than inferred from the absence of a generation record.
        Somebody asking who wrote a published allegation gets an answer on the
        row rather than from a silence."""
        assert compose().provenance["characterisation"] == "auditor"
        assert compose().provenance["generator"] == "deterministic_template"


class TestWhatTheRecordContributes:
    def test_the_letters_are_named_and_dated_rather_than_counted(self):
        """"Three letters" and "a reminder, an escalation and a letter to the
        chief executive" are the same number and not the same record."""
        body = compose().body
        assert "Escalation to the CEO, sent 2025-07-02" in body
        assert "Reminder 1, sent 2025-06-08" in body

    def test_what_is_outstanding_is_stated_against_what_was_asked(self):
        assert "5 of 7 item(s) remain outstanding" in compose().body

    def test_a_request_with_no_itemised_asks_says_so_rather_than_reporting_zero(self):
        """Zero outstanding on a request nobody itemised would read as a
        taxpayer who answered everything."""
        body = compose(
            requests=[corr.NoticeRequest("R-002", date(2025, 6, 1), 0, 0, [])]
        ).body
        assert "no itemised list was recorded" in body
        assert "0 of 0" not in body

    def test_the_basis_is_the_date_a_decision_was_recorded(self):
        assert "R-001: 2025-07-10, by A. Auditor" in compose().body

    def test_and_carries_none_of_the_determination_screens_vocabulary(self):
        """The treatment, the penalty position and the limb are the internal
        words of a decision screen. A published document is the last place they
        belong, and the auditor's own statement is what says what this is."""
        body = compose().body.lower()
        for internal in ("assess on the information available", "to be determined", "referred for penalty"):
            assert internal not in body

    def test_no_penalty_is_mentioned_anywhere(self):
        """For the reason no rung of the ladder mentions one: whether a penalty
        arises is not settled by silence, the amount follows a classification
        this platform does not hold, and a figure in a published document is a
        figure that gets quoted."""
        assert "penalty" not in compose().body.lower()
        assert "sar" not in compose().body.lower()

    def test_it_is_addressed_to_nobody(self):
        """Every other letter opens to a reader. This one is a statement about a
        taxpayer, and a salutation would make it a letter to them."""
        body = compose().body
        assert not body.startswith("Dear")
        assert "Dear" not in body


async def _overdue(session, case_id, *, number="REQ-001", days=63, items=3):
    request = TaxpayerRequest(
        case_id=uuid.UUID(str(case_id)),
        request_number=number,
        status=RequestStatus.SENT,
        sent_at=datetime.now(UTC) - timedelta(days=days),
    )
    session.add(request)
    await session.flush()
    for index in range(items):
        session.add(
            RequestItem(
                request_id=request.id,
                document_kind=DocumentKind.PURCHASE_REGISTER,
                description=f"Item {index + 1}",
                status=RequestItemStatus.OUTSTANDING,
            )
        )
    await session.commit()
    return request


async def _decide(session, case_id, request, **overrides):
    payload = {
        "basis": "The registers were not provided after the full standard.",
        "effect": "",
        "treatment": NonResponseTreatment.ASSESS_ON_AVAILABLE,
        "treatment_note": "",
        "penalty_position": PenaltyPosition.TO_BE_DETERMINED,
        "penalty_limb": None,
        "penalty_note": "",
        "citation_ids": [],
        "actor": "tester",
    }
    payload.update(overrides)
    row, reason = await determination.record(session, uuid.UUID(str(case_id)), request.id, **payload)
    assert row is not None, reason
    await session.commit()
    return row


class TestTheGate:
    async def test_a_notice_needs_a_recorded_decision_behind_it(self, session, case_id):
        """The ladder being climbed is not the same as somebody having taken a
        position on the silence, and a notice published ahead of the decision
        that justifies it is a notice ahead of its own basis."""
        await _overdue(session, case_id)
        record, reason = await notice.draft(
            session, uuid.UUID(str(case_id)), allegation=ALLEGATION
        )
        assert record is None
        assert reason == notice.NO_BASIS

    async def test_the_refusal_names_the_next_step_rather_than_the_failed_condition(self):
        """"No determination exists" is a fact about a table. The auditor needs
        to know which screen to open."""
        assert "Open the decision" in notice.NO_BASIS

    async def test_with_one_recorded_it_composes(self, session, case_id):
        request = await _overdue(session, case_id)
        await _decide(session, case_id, request)
        record, reason = await notice.draft(
            session, uuid.UUID(str(case_id)), allegation=ALLEGATION
        )
        assert record is not None, reason
        assert record.kind is CorrespondenceType.PUBLIC_NOTICE
        assert record.status is CorrespondenceStatus.DRAFT
        assert ALLEGATION in record.body

    async def test_an_allegation_of_whitespace_is_refused_even_with_a_basis(self, session, case_id):
        request = await _overdue(session, case_id)
        await _decide(session, case_id, request)
        record, reason = await notice.draft(session, uuid.UUID(str(case_id)), allegation="   ")
        assert record is None
        assert "does not write that sentence" in reason

    async def test_a_live_request_alongside_a_dead_one_is_shown_and_does_not_veto(
        self, session, case_id
    ):
        """An additional ask raised last month does not un-silence a taxpayer
        who ignored the opening one for the whole standard. Refusing there would
        be declining as a safe default."""
        first = await _overdue(session, case_id, number="REQ-001")
        await _overdue(session, case_id, number="REQ-002", days=3)
        await _decide(session, case_id, first)

        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.available is True
        assert "REQ-002" in found.undecided
        assert "REQ-001" not in found.undecided

    @pytest.mark.parametrize(
        "position", [PenaltyPosition.NOT_APPLICABLE, PenaltyPosition.TO_BE_DETERMINED]
    )
    async def test_the_penalty_position_does_not_gate_publication(self, session, case_id, position):
        """Publication and penalty are different consequences, and this platform
        holds no theory connecting them. Requiring a referral before a notice
        would be inventing one."""
        request = await _overdue(session, case_id)
        await _decide(session, case_id, request, penalty_position=position)
        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.available is True

    async def test_concluding_with_no_adjustment_does_not_gate_it_either(self, session, case_id):
        """That is a position about the tax. A taxpayer can owe nothing and
        still have obstructed the audit."""
        request = await _overdue(session, case_id)
        await _decide(session, case_id, request, treatment=NonResponseTreatment.NO_ADJUSTMENT)
        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.available is True


class TestWhatTheProspectShows:
    async def test_the_record_comes_back_even_when_no_notice_may_be_composed(
        self, session, case_id
    ):
        """An auditor told only "not yet" learns nothing about how far the case
        has got, and the undecided list is what says how to get there."""
        await _overdue(session, case_id)
        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.available is False
        assert [item.request_number for item in found.requests] == ["REQ-001"]
        assert found.undecided == ("REQ-001",)

    async def test_a_case_with_no_request_offers_nothing_and_says_why(self, session, case_id):
        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.available is False
        assert found.requests == ()
        assert found.basis == ()

    async def test_an_existing_draft_is_counted_so_a_second_is_a_choice(self, session, case_id):
        request = await _overdue(session, case_id)
        await _decide(session, case_id, request)
        await notice.draft(session, uuid.UUID(str(case_id)), allegation=ALLEGATION)
        await session.commit()

        found = await notice.prospect(session, uuid.UUID(str(case_id)))
        assert found.already_drafted == 1
        assert found.already_published == 0


class TestWhereTheNoticeSitsInTheVocabulary:
    def test_it_is_not_a_request_and_chases_nothing(self):
        """It asks the taxpayer for nothing and attaches to no request. In
        REQUEST_KINDS it would be counted as an ask nobody made; in
        CHASING_KINDS it would attach itself to a request it is not about."""
        from app.investigation.enums import REQUEST_KINDS

        assert CorrespondenceType.PUBLIC_NOTICE not in REQUEST_KINDS
        assert CorrespondenceType.PUBLIC_NOTICE not in CHASING_KINDS

    def test_it_is_outbound(self):
        assert not CorrespondenceType.PUBLIC_NOTICE.inbound
