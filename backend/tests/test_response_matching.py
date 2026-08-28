"""What came back, judged by reading it rather than by the fact that it came.

§6 of the implementation specification, and the four acceptance tests in §17
that turn on it:

    Round 2 partial response    Request marked PARTIAL and the linked issue
                                remains open
    Round 2 wrong document      Response is not counted sufficient merely from
                                the filename
    Round 2 extra document      Stored as unsolicited/unmapped and may be used
                                if relevant after review
    Round 1 initial docs only   No requested/received completeness count shown

All four are the same guarantee stated four ways: a request is answered by a
document that answers it, and nothing about the envelope establishes that.

The state this file exists to protect is PARTIAL, which the old single axis
could not express at all. A request naming twenty-eight transactions, answered
by a file covering twelve of them, was RECEIVED - and the twelve that were not
covered were invisible on every screen.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest

from app.domain.documents import DocumentKind, DocumentPack
from app.investigation.enums import RequestItemStatus, ResponseState, ValidationState
from app.investigation.matching import Arrival, item_status, match_item

pytestmark = pytest.mark.anyio


@dataclass
class FakeItem:
    """Just the fields the matcher reads, so a match can be tested on its own."""

    id: uuid.UUID
    document_kind: DocumentKind
    transaction_refs: list[str]
    status: RequestItemStatus = RequestItemStatus.OUTSTANDING


def item(
    kind: DocumentKind = DocumentKind.PURCHASE_INVOICE,
    refs: tuple[str, ...] = ("PI-0001", "PI-0002", "PI-0003"),
    status: RequestItemStatus = RequestItemStatus.OUTSTANDING,
) -> FakeItem:
    return FakeItem(id=uuid.uuid4(), document_kind=kind, transaction_refs=list(refs), status=status)


def arrival(
    kind: DocumentKind = DocumentKind.PURCHASE_INVOICE,
    *,
    filename: str = "invoices.xlsx",
    stated: DocumentKind | None = None,
    parsed: bool = True,
    refs: tuple[str, ...] = (),
    pack: DocumentPack = DocumentPack.ADDITIONAL,
) -> Arrival:
    """One document as the matcher sees it: what was read, not what was named."""
    return Arrival(
        document_id=uuid.uuid4(),
        filename=filename,
        stated_kind=stated or kind,
        read_kinds=frozenset({kind}) if kind is not None else frozenset(),
        parsed=parsed,
        pack=pack,
        references=frozenset(refs),
    )


class TestNothingCameBack:
    def test_an_item_with_no_submission_is_not_received(self):
        result = match_item(item(), [])
        assert result.response_state is ResponseState.NOT_RECEIVED
        assert result.validation_state is ValidationState.PENDING

    def test_and_it_says_what_it_is_waiting_for(self):
        result = match_item(item(DocumentKind.TRIAL_BALANCE), [])
        assert "trial balance" in result.reasoning.lower()

    def test_nothing_is_waiting_on_an_item_the_auditor_withdrew(self):
        result = match_item(item(status=RequestItemStatus.WITHDRAWN), [])
        assert result.response_state is ResponseState.NOT_RECEIVED
        assert "withdrew" in result.reasoning

    def test_an_item_nobody_answered_needs_no_review(self):
        assert match_item(item(), []).requires_auditor_review is False


class TestTheWrongDocument:
    """§17: a response is not counted sufficient merely from its filename."""

    def test_a_document_of_another_kind_does_not_answer_the_request(self):
        wrong = arrival(DocumentKind.BANK_STATEMENT, filename="purchase invoices Q3.xlsx")
        result = match_item(item(DocumentKind.PURCHASE_INVOICE), [wrong])
        assert result.validation_state is ValidationState.INVALID
        assert result.response_state is not ResponseState.RECEIVED

    def test_and_a_convincing_filename_changes_nothing(self):
        """The filename says purchase invoices; the sheets say bank statement."""
        wrong = arrival(DocumentKind.BANK_STATEMENT, filename="PURCHASE_INVOICES.xlsx")
        result = match_item(item(DocumentKind.PURCHASE_INVOICE), [wrong])
        assert result.validation_state is ValidationState.INVALID

    def test_nor_does_the_kind_the_uploader_claimed(self):
        """The upload form is a claim like any other. What was read decides."""
        wrong = arrival(
            DocumentKind.BANK_STATEMENT,
            stated=DocumentKind.PURCHASE_INVOICE,
            filename="anything.xlsx",
        )
        result = match_item(item(DocumentKind.PURCHASE_INVOICE), [wrong])
        assert result.validation_state is ValidationState.INVALID

    def test_it_names_both_kinds_so_the_auditor_can_act(self):
        wrong = arrival(DocumentKind.BANK_STATEMENT, filename="sent.xlsx")
        result = match_item(item(DocumentKind.PURCHASE_INVOICE), [wrong])
        assert "bank statement" in result.reasoning.lower()
        assert "purchase invoice" in result.reasoning.lower()
        assert "'sent.xlsx'" in result.reasoning

    def test_a_file_that_would_not_parse_is_not_evidence_yet(self):
        broken = arrival(DocumentKind.PURCHASE_INVOICE, parsed=False, filename="corrupt.xlsx")
        result = match_item(item(DocumentKind.PURCHASE_INVOICE), [broken])
        assert result.validation_state is ValidationState.INVALID
        assert "could not be read" in result.reasoning

    def test_an_invalid_response_still_wants_a_person_to_look(self):
        wrong = arrival(DocumentKind.BANK_STATEMENT)
        assert match_item(item(), [wrong]).requires_auditor_review is True


class TestAPartialResponse:
    """§17: the request is marked PARTIAL and the linked issue remains open."""

    def test_covering_some_of_what_was_asked_for_is_partial(self):
        some = arrival(refs=("PI-0001", "PI-0002"))
        result = match_item(item(refs=("PI-0001", "PI-0002", "PI-0003")), [some])
        assert result.response_state is ResponseState.PARTIAL
        assert result.validation_state is ValidationState.VALID

    def test_it_names_exactly_what_is_missing(self):
        some = arrival(refs=("PI-0001",))
        result = match_item(item(refs=("PI-0001", "PI-0002", "PI-0003")), [some])
        assert set(result.missing_components) == {"PI-0002", "PI-0003"}

    def test_and_counts_both_sides_in_words(self):
        some = arrival(refs=("PI-0001",))
        result = match_item(item(refs=("PI-0001", "PI-0002", "PI-0003")), [some])
        assert "1 of the 3" in result.reasoning

    def test_a_partial_response_leaves_the_item_outstanding(self):
        """Which is what keeps the issue behind it open."""
        assert (
            item_status(RequestItemStatus.OUTSTANDING, [], ResponseState.PARTIAL)
            is RequestItemStatus.OUTSTANDING
        )

    def test_several_documents_together_can_cover_everything(self):
        """One request item may need more than one document."""
        first = arrival(refs=("PI-0001",))
        second = arrival(refs=("PI-0002", "PI-0003"))
        result = match_item(item(refs=("PI-0001", "PI-0002", "PI-0003")), [first, second])
        assert result.response_state is ResponseState.RECEIVED
        assert result.missing_components == ()


class TestWhatCannotBePlaced:
    def test_the_right_kind_carrying_no_matching_reference_is_unclear(self):
        """Not partial: partial means some of it landed, and none of this did."""
        unrelated = arrival(refs=("XX-9999",))
        result = match_item(item(refs=("PI-0001", "PI-0002")), [unrelated])
        assert result.response_state is ResponseState.UNCLEAR
        assert result.validation_state is ValidationState.VALID

    def test_and_it_says_the_document_may_still_answer_the_question(self):
        unrelated = arrival(refs=("XX-9999",))
        result = match_item(item(refs=("PI-0001",)), [unrelated])
        assert "may still answer" in result.reasoning

    def test_a_document_carrying_no_reference_at_all_is_not_scored_against_them(self):
        """Whether a document carries transaction references is a property of
        its type, not a shortfall. A trial balance holds account codes, and the
        references on a reconciliation issue are a line label rather than a
        transaction - scoring one against the other reports a failure that was
        never testable.
        """
        balance = arrival(DocumentKind.TRIAL_BALANCE, refs=())
        result = match_item(item(DocumentKind.TRIAL_BALANCE, refs=("Sales value",)), [balance])
        assert result.response_state is ResponseState.RECEIVED
        assert "no transaction references" in result.reasoning

    def test_and_the_distinction_is_carrying_none_against_carrying_others(self):
        """Carrying references that are all the wrong ones is the interesting state."""
        elsewhere = arrival(refs=("XX-9999",))
        assert match_item(item(refs=("PI-0001",)), [elsewhere]).response_state is ResponseState.UNCLEAR

    def test_an_item_naming_no_transactions_is_answered_by_arrival(self):
        """There is nothing to count against, and saying so is the honest state."""
        anything = arrival(DocumentKind.TRIAL_BALANCE, refs=())
        result = match_item(item(DocumentKind.TRIAL_BALANCE, refs=()), [anything])
        assert result.response_state is ResponseState.RECEIVED
        assert "no individual transactions" in result.reasoning


class TestSufficiencyIsNeverInferred:
    """The third axis is a person's, and no arithmetic here advances it."""

    def test_a_complete_valid_response_still_asks_for_a_person(self):
        complete = arrival(refs=("PI-0001", "PI-0002", "PI-0003"))
        result = match_item(item(), [complete])
        assert result.response_state is ResponseState.RECEIVED
        assert result.requires_auditor_review is True

    def test_it_says_the_judgement_is_the_auditors(self):
        complete = arrival(refs=("PI-0001", "PI-0002", "PI-0003"))
        assert "yours" in match_item(item(), [complete]).reasoning

    def test_a_reviewer_calling_it_insufficient_outranks_a_clean_count(self):
        assert (
            item_status(RequestItemStatus.OUTSTANDING, _judged("INSUFFICIENT"), ResponseState.RECEIVED)
            is RequestItemStatus.INSUFFICIENT
        )

    def test_and_calling_it_sufficient_outranks_an_incomplete_one(self):
        """They have read the document; the count has not."""
        assert (
            item_status(RequestItemStatus.OUTSTANDING, _judged("SUFFICIENT"), ResponseState.PARTIAL)
            is RequestItemStatus.RECEIVED
        )

    def test_a_withdrawal_is_never_recomputed(self):
        assert (
            item_status(RequestItemStatus.WITHDRAWN, _judged("SUFFICIENT"), ResponseState.RECEIVED)
            is RequestItemStatus.WITHDRAWN
        )


class TestArrivalAloneNoLongerClosesARequest:
    """The defect this phase exists to fix, pinned directly.

    `_item_status` used to end by returning RECEIVED for anything that had
    arrived, so a bank statement sent against a request for purchase invoices
    closed the item and the screen showed the request answered.
    """

    def test_something_arriving_does_not_close_the_item(self):
        assert (
            item_status(RequestItemStatus.OUTSTANDING, _arrived(), ResponseState.UNCLEAR)
            is RequestItemStatus.OUTSTANDING
        )

    def test_nor_does_a_response_reaching_only_part_of_the_ask(self):
        assert (
            item_status(RequestItemStatus.OUTSTANDING, _arrived(), ResponseState.PARTIAL)
            is RequestItemStatus.OUTSTANDING
        )

    def test_only_a_complete_responsive_answer_does(self):
        assert (
            item_status(RequestItemStatus.OUTSTANDING, _arrived(), ResponseState.RECEIVED)
            is RequestItemStatus.RECEIVED
        )


class TestUnsolicitedDocuments:
    """§17: an extra document is stored as unsolicited, not discarded."""

    def test_the_opening_pack_is_not_unsolicited(self):
        assert arrival(pack=DocumentPack.INITIAL).from_taxpayer is False

    def test_a_document_answering_a_request_is_not_unsolicited(self):
        assert arrival(pack=DocumentPack.ADDITIONAL).from_taxpayer is True

    def test_one_sent_against_nothing_is(self):
        assert arrival(pack=DocumentPack.UNSOLICITED).from_taxpayer is True


@dataclass
class FakeSubmission:
    """Only the field the status derivation reads."""

    sufficiency: str


def _judged(sufficiency: str) -> list[FakeSubmission]:
    return [FakeSubmission(sufficiency=sufficiency)]


def _arrived() -> list[FakeSubmission]:
    """Something turned up and nobody has ruled on it yet."""
    return _judged("PENDING_REVIEW")
