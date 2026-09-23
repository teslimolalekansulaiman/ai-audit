"""The day-60 decision, and what it leaves behind.

Everything here is about restraint. The screen assembles a record, a cost and a
set of provisions, and then decides none of it: no treatment is recommended, no
penalty is proposed, no amount is calculated anywhere, and no provision is
named that the corpus did not return.

The other half is what recording one does *not* do. It does not close the case,
does not advance its status, signs nothing off and creates no finding - and a
report on a case where everything arrived on time carries no section about a
non-response at all, because the heading itself would be the assertion.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.documents import DocumentKind
from app.investigation import determination
from app.investigation.enums import (
    NON_RESPONSE_TREATMENT_LABELS,
    PENALTY_LIMB_LABELS,
    PENALTY_POSITION_LABELS,
    NonResponseTreatment,
    PenaltyPosition,
    RequestItemStatus,
    RequestStatus,
)
from app.investigation.models import NonResponseDetermination, RequestItem, TaxpayerRequest

pytestmark = pytest.mark.anyio


@dataclass
class _Hit:
    reference: str
    title: str
    excerpt: str
    source: str = "corpus"
    score: float = 0.9
    citation_id: str = ""


class _Corpus:
    configured = True

    def __init__(self, hits: list[_Hit]) -> None:
        self.hits = hits
        self.asked: list[str] = []

    async def search(self, query: str, *, top_k: int = 3) -> list[_Hit]:
        self.asked.append(query)
        return self.hits[:top_k]

    def describe(self) -> str:
        return "the regulatory corpus"

    def subject(self) -> str:
        return "the regulatory corpus"


class _Empty:
    configured = True

    async def search(self, query: str, *, top_k: int = 3) -> list[_Hit]:
        return []

    def describe(self) -> str:
        return "the regulatory corpus"

    def subject(self) -> str:
        return "the regulatory corpus"


COOPERATION = _Hit(
    reference="VAT Implementing Regulations, Article 64(6)",
    title="Examination and assessment procedures",
    excerpt="taxable persons shall cooperate in respect of the examination.",
    citation_id="coop-1",
)
MEASURES = _Hit(
    reference="VAT Implementing Regulations, Article 64(9)",
    title="Examination and assessment procedures",
    excerpt="officials may take additional measures to obtain the records.",
    citation_id="meas-1",
)


async def _overdue(session, case_id, *, days: int = 63, items: int = 3):
    request = TaxpayerRequest(
        case_id=uuid.UUID(str(case_id)),
        request_number="REQ-001",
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


class TestWhatTheScreenShows:
    async def test_the_record_as_it_stands(self, session, case_id):
        request = await _overdue(session, case_id)
        found, reason = await determination.prospect(session, uuid.UUID(str(case_id)), request.id)
        assert found is not None, reason
        assert found.days_elapsed == 63
        assert len(found.outstanding) == 3
        assert found.already_decided is False

    async def test_a_request_on_another_case_is_refused(self, session, case_id):
        found, reason = await determination.prospect(session, uuid.UUID(str(case_id)), uuid.uuid4())
        assert found is None
        assert "not on this case" in reason

    async def test_a_clock_that_never_ran_opens_no_screen(self, session, case_id):
        # A decision taken against a period nobody can measure is one the
        # taxpayer can dispute on its face.
        request = await _overdue(session, case_id)
        request.sent_at = None
        await session.commit()
        found, reason = await determination.prospect(session, uuid.UUID(str(case_id)), request.id)
        assert found is None
        assert "no date" in reason


class TestTheCostOfTheAbsence:
    async def test_an_unmeasured_case_says_so_rather_than_reporting_zero(self, session, case_id):
        # Nothing has been run, so nothing was blocked - which on a counter
        # looks identical to a round that ran and found nothing blocked.
        cost = await determination.cost_of_the_absence(session, uuid.UUID(str(case_id)))
        assert cost.unmeasured
        assert "not been measured" in cost.statement()

    async def test_the_statement_is_about_the_audit_not_the_taxpayer(self, session, case_id):
        cost = await determination.cost_of_the_absence(session, uuid.UUID(str(case_id)))
        wording = cost.statement().lower()
        assert "failed" not in wording
        assert "taxpayer" not in wording


class TestTheProvisionsAreRetrievedAndNeverRecited:
    async def test_the_queries_ask_about_obligations_not_article_numbers(self, session, case_id):
        corpus = _Corpus([COOPERATION, MEASURES])
        request = await _overdue(session, case_id)
        await determination.prospect(session, uuid.UUID(str(case_id)), request.id, regulation=corpus)
        assert corpus.asked
        for query in corpus.asked:
            assert not any(character.isdigit() for character in query), (
                "a query naming an article is a citation written into the code"
            )

    async def test_what_comes_back_is_shown_with_its_citation(self, session, case_id):
        corpus = _Corpus([COOPERATION])
        request = await _overdue(session, case_id)
        found, _ = await determination.prospect(
            session, uuid.UUID(str(case_id)), request.id, regulation=corpus
        )
        assert [p.reference for p in found.provisions] == [COOPERATION.reference]
        assert found.provisions[0].citation_id == "coop-1"
        assert found.provisions_note == ""

    async def test_an_empty_corpus_leaves_no_provisions_and_says_why(self, session, case_id):
        # Silence here would read as "there is no such obligation".
        request = await _overdue(session, case_id)
        found, _ = await determination.prospect(
            session, uuid.UUID(str(case_id)), request.id, regulation=_Empty()
        )
        assert found.provisions == ()
        assert "returned nothing" in found.provisions_note

    async def test_no_corpus_at_all_is_the_same_answer(self, session, case_id):
        request = await _overdue(session, case_id)
        found, _ = await determination.prospect(session, uuid.UUID(str(case_id)), request.id)
        assert found.provisions == ()
        assert found.provisions_note

    async def test_the_note_is_a_sentence_when_there_is_no_corpus(self, session, case_id):
        """The state every installation is in until somebody loads one.

        The note names the source and then gives it a verb, and the source's
        own description is a clause - so the sentence an auditor read on the
        decision screen was "No regulatory corpus is loaded returned nothing
        for the questions this screen asks".
        """
        from app.rag.source import CorpusRegulationSource

        request = await _overdue(session, case_id)
        unloaded = CorpusRegulationSource(session=None, llm=None, loaded=False, corpus={})
        found, _ = await determination.prospect(
            session, uuid.UUID(str(case_id)), request.id, regulation=unloaded
        )

        assert found.provisions_note.startswith("No regulatory corpus returned nothing")
        assert "is loaded returned" not in found.provisions_note


class TestRecordingAPosition:
    async def _record(self, session, case_id, request, **overrides):
        payload = {
            "basis": "The registers were not provided after two reminders.",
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
        return await determination.record(session, uuid.UUID(str(case_id)), request.id, **payload)

    async def test_the_basis_is_required(self, session, case_id):
        request = await _overdue(session, case_id)
        row, reason = await self._record(session, case_id, request, basis="   ")
        assert row is None
        assert "basis" in reason

    async def test_referring_a_penalty_needs_the_limb(self, session, case_id):
        # Which limb applies is the auditor's characterisation, and the system
        # will not pick one to let the form save.
        request = await _overdue(session, case_id)
        row, reason = await self._record(session, case_id, request, penalty_position=PenaltyPosition.REFERRED)
        assert row is None
        assert "characterisation" in reason

    async def test_what_was_missing_is_frozen_at_the_moment_of_deciding(self, session, case_id):
        request = await _overdue(session, case_id)
        row, _ = await self._record(session, case_id, request)
        await session.commit()
        assert len(row.outstanding) == 3
        assert row.days_elapsed == 63

    async def test_the_effect_falls_back_to_the_derived_sentence(self, session, case_id):
        request = await _overdue(session, case_id)
        row, _ = await self._record(session, case_id, request, effect="")
        assert row.effect, "an empty narrative falls back to the measured one, never to nothing"

    async def test_a_citation_nobody_retrieved_is_dropped(self, session, case_id):
        # A reference in a report is a thing somebody will look up.
        request = await _overdue(session, case_id)
        row, _ = await self._record(session, case_id, request, citation_ids=["invented-by-the-caller"])
        assert row.citations == []

    async def test_only_the_ones_the_auditor_ticked_are_kept(self, session, case_id):
        corpus = _Corpus([COOPERATION, MEASURES])
        request = await _overdue(session, case_id)
        row, reason = await determination.record(
            session,
            uuid.UUID(str(case_id)),
            request.id,
            basis="Concluded on what was provided.",
            effect="",
            treatment=NonResponseTreatment.ASSESS_ON_AVAILABLE,
            treatment_note="",
            penalty_position=PenaltyPosition.NOT_APPLICABLE,
            penalty_limb=None,
            penalty_note="",
            citation_ids=["coop-1"],
            actor="tester",
            regulation=corpus,
        )
        assert row is not None, reason
        assert [c["citation_id"] for c in row.citations] == ["coop-1"]

    async def test_recording_does_not_move_the_case(self, session, client, case_id):
        # The whole point of a screen that asks somebody to decide.
        before = (await client.get(f"/api/cases/{case_id}")).json()["status"]
        request = await _overdue(session, case_id)
        await self._record(session, case_id, request)
        await session.commit()
        after = (await client.get(f"/api/cases/{case_id}")).json()["status"]
        assert after == before

    async def test_and_creates_no_finding(self, session, case_id):
        from sqlalchemy import func, select

        from app.investigation.models import Finding

        request = await _overdue(session, case_id)
        await self._record(session, case_id, request)
        await session.commit()
        total = await session.scalar(
            select(func.count(Finding.id)).where(Finding.case_id == uuid.UUID(str(case_id)))
        )
        assert total == 0

    async def test_it_stops_that_request_escalating(self, session, case_id):
        from app.investigation import clocks
        from app.investigation.sla import ResponseState

        request = await _overdue(session, case_id)
        await self._record(session, case_id, request)
        await session.commit()
        standing = await clocks.for_case(session, uuid.UUID(str(case_id)))
        assert standing[0].state is ResponseState.NON_RESPONSE_RECORDED

    async def test_deciding_twice_revises_rather_than_duplicates(self, session, case_id):
        from sqlalchemy import func, select

        request = await _overdue(session, case_id)
        await self._record(session, case_id, request, basis="First attempt.")
        await session.commit()
        await self._record(session, case_id, request, basis="Corrected basis.")
        await session.commit()
        total = await session.scalar(
            select(func.count(NonResponseDetermination.id)).where(
                NonResponseDetermination.request_id == request.id
            )
        )
        assert total == 1


class TestNoAmountAnywhere:
    def test_the_table_has_no_amount_column(self):
        names = {column.name for column in NonResponseDetermination.__table__.columns}
        assert not {n for n in names if "amount" in n or "fine" in n or "sar" in n.lower()}

    def test_nothing_in_the_vocabulary_names_a_figure(self):
        # The Law sets a ceiling and a published classification sets the
        # amount; neither is this platform's to state or to compute.
        for labels in (
            NON_RESPONSE_TREATMENT_LABELS,
            PENALTY_POSITION_LABELS,
            PENALTY_LIMB_LABELS,
        ):
            for label in labels.values():
                assert not any(character.isdigit() for character in label)

    def test_no_position_or_limb_is_a_default(self):
        from app.investigation.schemas import RecordDeterminationBody

        fields = RecordDeterminationBody.model_fields
        assert fields["treatment"].is_required()
        assert fields["penalty_position"].is_required()
        assert fields["penalty_limb"].default is None


class TestThroughTheApi:
    async def test_the_decision_screen(self, client, session, case_id):
        request = await _overdue(session, case_id)
        shown = await client.get(f"/api/cases/{case_id}/investigation/requests/{request.id}/decision")
        assert shown.status_code == 200, shown.text
        body = shown.json()
        assert body["days_elapsed"] == 63
        assert len(body["outstanding"]) == 3
        assert body["cost"]["unmeasured"] is True
        assert body["already_decided"] is False

    async def test_recording_through_the_api(self, client, session, case_id):
        request = await _overdue(session, case_id)
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/determination",
            json={
                "basis": "Concluded on the registers that were provided.",
                "treatment": "ASSESS_ON_AVAILABLE",
                "penalty_position": "REFERRED",
                "penalty_limb": "ANOTHER_PROVISION_BREACHED",
                "penalty_note": "The duty to provide the information requested was not met.",
            },
        )
        assert posted.status_code == 201, posted.text
        body = posted.json()
        assert body["treatment_label"] == "Assess on the information available"
        assert body["penalty_position_label"] == "Referred for penalty"
        assert body["penalty_limb_label"]

    async def test_a_determination_without_a_basis_is_refused(self, client, session, case_id):
        request = await _overdue(session, case_id)
        posted = await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/determination",
            json={"basis": "", "treatment": "NO_ADJUSTMENT", "penalty_position": "NOT_APPLICABLE"},
        )
        assert posted.status_code == 422

    async def test_the_case_lists_what_was_decided(self, client, session, case_id):
        request = await _overdue(session, case_id)
        await client.post(
            f"/api/cases/{case_id}/investigation/requests/{request.id}/determination",
            json={
                "basis": "Concluded.",
                "treatment": "NO_ADJUSTMENT",
                "penalty_position": "NOT_APPLICABLE",
            },
        )
        listed = (await client.get(f"/api/cases/{case_id}/investigation/determinations")).json()
        assert len(listed) == 1
        assert listed[0]["basis"] == "Concluded."


class TestWhatTheReportSays:
    def test_the_section_is_omitted_where_nothing_was_recorded(self):
        # Not an empty heading. "Information requested and not provided" over
        # an auditor-input prompt states that there was a non-response.
        from app.investigation import report

        section = next(s for s in report.FALLBACK_SECTIONS if s["key"] == "non_response")
        assert section["omit_when_empty"] is True

    def test_every_other_section_still_prompts_when_empty(self):
        from app.investigation import report

        others = [s for s in report.FALLBACK_SECTIONS if s["key"] != "non_response"]
        assert all(not s.get("omit_when_empty") for s in others), (
            "an empty Conclusion is an instruction to the auditor, not an assertion"
        )

    def test_the_eight_sources_are_registered_rather_than_hard_coded(self):
        from app.investigation import report

        registered = set(report.FIELD_SOURCES.values())
        for source in (
            "outcome.information_requested",
            "outcome.information_not_provided",
            "outcome.reminders_issued",
            "outcome.non_response_effect",
            "outcome.basis_for_proceeding",
            "outcome.treatment_adopted",
            "outcome.penalty_consideration",
            "outcome.cooperation_references",
        ):
            assert source in registered

    def test_a_determination_reached_without_reminders_says_so(self):
        from app.investigation.report import _reminders_text

        # A determination after two reminders and one after none are different
        # audits, and the report must not read the same for both.
        assert "No reminder" in _reminders_text([{"reminders": []}])
        assert "Reminder 1" in _reminders_text([{"reminders": [{"number": 1, "sent_on": "2026-08-29"}]}])
