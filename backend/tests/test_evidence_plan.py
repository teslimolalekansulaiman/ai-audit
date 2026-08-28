"""The smallest plan that would settle what is open, rather than everything that might help.

§4 of the implementation specification, and its anti-shopping-list rule: ask
first whether an open issue can be resolved from evidence already held, and if
not, recommend the smallest targeted request that materially changes the
assessment. Consolidate what overlaps. Every request links to at least one open
issue. An empty plan is a valid answer.

Two things this deliberately does not do. It carries no model confidence - a
request has a priority and a stated reason, both of which an auditor can argue
with, where a model's "HIGH" is a number nobody can. And it computes nothing
about the population itself: which transactions, how many and worth how much are
the engine's, because a sample nobody can reproduce is a sample nobody can
defend.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind, ParseStatus, Priority
from app.investigation.evidence_plan import Candidate, plan
from app.investigation.models import Dataset
from app.models import CaseDocument

from .conftest import XLSX

pytestmark = pytest.mark.anyio


def candidate(
    kind: DocumentKind = DocumentKind.PURCHASE_INVOICE,
    *,
    issue: str = "Input VAT on blocked expenses",
    priority: Priority = Priority.HIGH,
    population: int = 12,
    refs: tuple[str, ...] = ("PI-0001", "PI-0002"),
    state_id: uuid.UUID | None = None,
) -> Candidate:
    return Candidate(
        flag_state_id=state_id or uuid.uuid4(),
        issue_title=issue,
        document_kind=kind,
        proves="What the purchase was for",
        expected_resolution="Settles whether the input VAT was recoverable.",
        priority=priority,
        population_count=population,
        population_value=Decimal("1000.00"),
        references=refs,
        sampling_method="Highest value",
        sampling_criteria=("value",),
    )


async def attach(session, case_id, kind: DatasetKind, *, rows: int = 40, parsed: bool = True):
    """Puts a document in the case the way an upload would."""
    document = CaseDocument(
        case_id=uuid.UUID(case_id),
        document_kind=DocumentKind.PURCHASE_REGISTER,
        filename="supplied.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook; the planner reads the dataset, not the bytes",
    )
    session.add(document)
    await session.flush()
    session.add(
        Dataset(
            case_id=uuid.UUID(case_id),
            document_id=document.id,
            kind=kind,
            version=1,
            checksum=uuid.uuid4().hex,
            row_count=rows,
            parse_status=ParseStatus.PARSED if parsed else ParseStatus.FAILED,
        )
    )
    await session.flush()


class TestAskingOnlyForWhatIsNotHeld:
    """The anti-shopping-list rule, which is the whole point of a planning pass."""

    async def test_a_document_the_case_already_holds_is_not_requested(self, session, case_id):
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER)
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_REGISTER)])
        assert built.proposed == []

    async def test_and_the_withheld_request_says_why_rather_than_vanishing(self, session, case_id):
        """A decision the auditor may disagree with has to be visible to disagree with."""
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER)
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_REGISTER)])
        assert len(built.withheld) == 1
        assert "already holds" in built.withheld[0].withheld

    async def test_it_names_the_conditions_under_which_to_ask_anyway(self, session, case_id):
        """§4 allows re-requesting held evidence, but only with a stated reason."""
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER)
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_REGISTER)])
        reason = built.withheld[0].withheld
        assert "unreadable" in reason and "wrong period" in reason

    async def test_a_file_that_failed_to_parse_is_not_evidence_held(self, session, case_id):
        """Treating it as held is how the one document that would settle it stops being asked for."""
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER, parsed=False)
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_REGISTER)])
        assert len(built.proposed) == 1

    async def test_a_document_not_held_is_requested(self, session, case_id):
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_INVOICE)])
        assert len(built.proposed) == 1


class TestConsolidation:
    async def test_two_issues_wanting_the_same_document_are_one_request(self, session, case_id):
        built = await plan(
            session,
            case_id,
            [
                candidate(issue="Input VAT on blocked expenses"),
                candidate(issue="Unsupported zero rating"),
            ],
        )
        assert len(built.proposed) == 1

    async def test_the_merged_request_still_traces_to_every_issue(self, session, case_id):
        """What consolidation would otherwise destroy, and the reason for the link table."""
        built = await plan(
            session,
            case_id,
            [candidate(issue="Blocked expenses"), candidate(issue="Zero rating")],
        )
        request = built.proposed[0]
        assert len(request.issues) == 2
        assert set(request.issue_titles) == {"Blocked expenses", "Zero rating"}

    async def test_it_takes_the_most_urgent_priority_of_the_issues_it_serves(self, session, case_id):
        """An item settling a Critical is not Medium because it also settles something smaller."""
        built = await plan(
            session,
            case_id,
            [
                candidate(issue="Smaller", priority=Priority.MEDIUM),
                candidate(issue="Larger", priority=Priority.CRITICAL),
            ],
        )
        assert built.proposed[0].priority is Priority.CRITICAL

    async def test_the_scope_carries_the_references_from_both(self, session, case_id):
        built = await plan(
            session,
            case_id,
            [
                candidate(issue="A", refs=("PI-0001", "PI-0002")),
                candidate(issue="B", refs=("PI-0002", "PI-0009")),
            ],
        )
        refs = built.proposed[0].scope["transaction_refs"]
        assert refs == ["PI-0001", "PI-0002", "PI-0009"], "deduplicated, nothing dropped"

    async def test_different_documents_stay_separate(self, session, case_id):
        built = await plan(
            session,
            case_id,
            [candidate(DocumentKind.PURCHASE_INVOICE), candidate(DocumentKind.CONTRACT)],
        )
        assert len(built.proposed) == 2

    async def test_a_merged_request_says_what_it_would_settle(self, session, case_id):
        built = await plan(session, case_id, [candidate(issue="A"), candidate(issue="B")])
        assert "2 open issue(s)" in built.proposed[0].expected_resolution


class TestWhatTheRequestCarries:
    async def test_every_request_links_to_at_least_one_issue(self, session, case_id):
        """§4: a request that resolves nothing open should not have been made."""
        built = await plan(session, case_id, [candidate(), candidate(DocumentKind.CONTRACT)])
        assert all(request.issues for request in built.requests)

    async def test_the_scope_is_structured_rather_than_prose(self, session, case_id):
        """An auditor has to narrow it and the composer has to render it."""
        built = await plan(session, case_id, [candidate()])
        scope = built.proposed[0].scope
        assert set(scope) >= {"transaction_refs", "sampling_method", "population_count"}

    async def test_it_states_what_becomes_possible_rather_than_only_what_it_proves(self, session, case_id):
        built = await plan(session, case_id, [candidate()])
        request = built.proposed[0]
        assert request.expected_resolution and request.expected_resolution != request.proves

    async def test_nothing_carries_a_confidence_rating(self, session, case_id):
        """Decision D3: a priority and a reason, both of which can be argued with."""
        built = await plan(session, case_id, [candidate()])
        request = built.proposed[0]
        assert not hasattr(request, "confidence")
        assert request.priority in set(Priority)


class TestAnEmptyPlanIsValid:
    async def test_no_open_issue_means_no_requests(self, session, case_id):
        built = await plan(session, case_id, [])
        assert built.proposed == []

    async def test_and_it_says_so_rather_than_showing_an_empty_screen(self, session, case_id):
        built = await plan(session, case_id, [])
        assert any("does not already hold" in note for note in built.notes)

    async def test_everything_held_reads_as_a_plan_rather_than_a_failure(self, session, case_id):
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER)
        built = await plan(session, case_id, [candidate(DocumentKind.PURCHASE_REGISTER)])
        assert any("valid plan rather than an empty one" in note for note in built.notes)


class TestTheOrderItIsPutIn:
    async def test_the_most_urgent_first(self, session, case_id):
        built = await plan(
            session,
            case_id,
            [
                candidate(DocumentKind.CONTRACT, priority=Priority.LOW),
                candidate(DocumentKind.PURCHASE_INVOICE, priority=Priority.CRITICAL),
            ],
        )
        assert built.requests[0].priority is Priority.CRITICAL

    async def test_and_what_was_withheld_last(self, session, case_id):
        await attach(session, case_id, DatasetKind.PURCHASE_REGISTER)
        built = await plan(
            session,
            case_id,
            [
                candidate(DocumentKind.PURCHASE_REGISTER, priority=Priority.CRITICAL),
                candidate(DocumentKind.PURCHASE_INVOICE, priority=Priority.LOW),
            ],
        )
        assert not built.requests[0].withheld
        assert built.requests[-1].withheld
