"""What to do about one issue, and the sentence that says why.

Four buttons with nothing to choose between them is a worse screen than two, so
each issue arrives with one action marked and a reason for it. What is tested
here is that the reason is *derived* - every branch reads something the round
recorded, and the same inputs always produce the same answer.

Two properties matter more than any individual branch and both have a test of
their own. The engine never recommends confirming a finding on its own
authority where the evidence has not come back, and an issue already asked about
is recommended nothing at all, because the thing to do about it has been done
and recommending it again has the auditor write twice about one question.
"""

import uuid
from decimal import Decimal

from app.domain.documents import DocumentKind
from app.investigation.enums import (
    LifecycleTransition,
    RecommendedAction,
    RecommendedOutcome,
    RequestItemStatus,
    ResponseState,
)
from app.investigation.next_action import Proposed, Recommendation, recommend
from app.investigation.reassessment import Delta, EvidenceSeen, Reassessment

D = Decimal


def _issue(**kwargs) -> Reassessment:
    defaults = dict(
        flag_id=uuid.uuid4(),
        flag_code="SR-DUP-001",
        title="Duplicate invoice references",
        transition=LifecycleTransition.NEW,
        delta=Delta(records_before=12, records_after=12),
        recommended=RecommendedOutcome.MORE_EVIDENCE_REQUIRED,
    )
    defaults.update(kwargs)
    return Reassessment(**defaults)


def _seen(*, answered: bool, label="Sales invoices") -> EvidenceSeen:
    return EvidenceSeen(
        kind_label=label,
        response_state=ResponseState.RECEIVED if answered else ResponseState.NOT_RECEIVED,
        status=RequestItemStatus.RECEIVED if answered else RequestItemStatus.OUTSTANDING,
    )


class TestWhatIsRecommended:
    def test_an_issue_with_nothing_left_of_it_is_not_a_finding(self):
        found = recommend(
            _issue(
                transition=LifecycleTransition.RESOLVED,
                delta=Delta(records_before=40, records_after=0),
                recommended=RecommendedOutcome.CLEAR_ISSUE,
            )
        )
        assert found.action is RecommendedAction.NOT_A_FINDING
        assert "40 record(s)" in found.because
        assert "none of them survives" in found.because

    def test_an_issue_already_asked_about_recommends_nothing(self):
        """The thing to do has been done. Recommending it again is a second
        letter to the taxpayer about a question they have not had time to
        answer, which is how a case burns a round."""
        found = recommend(_issue(evidence=(_seen(answered=False, label="Bank statement"),)))
        assert found.action is RecommendedAction.AWAIT_REPLY
        assert "Bank statement" in found.because
        assert not found.is_an_ask

    def test_evidence_back_and_the_issue_standing_recommends_confirming(self):
        found = recommend(
            _issue(
                evidence=(_seen(answered=True),),
                delta=Delta(records_before=12, records_after=9),
                recommended=RecommendedOutcome.PROPOSE_FINDING,
            )
        )
        assert found.action is RecommendedAction.CONFIRM_FINDING
        assert "9 record(s)" in found.because

    def test_a_proposed_document_is_the_recommended_ask_and_is_named(self):
        found = recommend(
            _issue(),
            [Proposed(DocumentKind.BANK_STATEMENT, proves="The payment reached the supplier.")],
        )
        assert found.action is RecommendedAction.ASK_FOR_DOCUMENT
        assert found.document_kind is DocumentKind.BANK_STATEMENT
        assert "bank statement" in found.because.lower()
        assert "payment reached the supplier" in found.because

    def test_with_no_document_that_would_settle_it_the_ask_is_a_question(self):
        """The branch that made the fourth button worth having. The figures are
        established and no document on the taxonomy answers it - what is missing
        is the taxpayer's account, and before this there was nowhere to ask."""
        found = recommend(_issue())
        assert found.action is RecommendedAction.ASK_FOR_INFORMATION
        assert found.document_kind is None
        assert "taxpayer's own account" in found.because

    def test_the_highest_priority_proposal_is_the_one_named(self):
        found = recommend(
            _issue(),
            [
                Proposed(DocumentKind.CONTRACT, proves="The terms agreed."),
                Proposed(DocumentKind.SALES_INVOICE, proves="What was charged."),
            ],
        )
        assert found.document_kind is DocumentKind.CONTRACT, "the caller orders by priority"


class TestTheEngineDoesNotDecide:
    def test_confirming_is_never_recommended_before_the_evidence_is_back(self):
        """Structurally, across every shape this can be handed. An engine that
        recommends confirming on an issue nobody has tested is one step from an
        engine that confirms."""
        for outcome in RecommendedOutcome:
            for waiting in (True, False):
                found = recommend(_issue(recommended=outcome, evidence=(_seen(answered=not waiting),)))
                if found.action is RecommendedAction.CONFIRM_FINDING:
                    assert not waiting, outcome
                    assert outcome is RecommendedOutcome.PROPOSE_FINDING

    def test_a_recommendation_always_says_why(self):
        for proposed in ((), (Proposed(DocumentKind.TRIAL_BALANCE),)):
            for outcome in RecommendedOutcome:
                found = recommend(_issue(recommended=outcome), proposed)
                assert found.because.strip(), (outcome, proposed)
                assert found.because.endswith("."), found.because

    def test_a_document_is_named_only_where_one_is_being_asked_for(self):
        for outcome in RecommendedOutcome:
            found = recommend(_issue(recommended=outcome))
            if found.document_kind is not None:
                assert found.action is RecommendedAction.ASK_FOR_DOCUMENT

    def test_no_recommendation_carries_a_confidence(self):
        """Rule 3. A model's "HIGH" is fake precision; the reason is the thing
        an auditor can argue with, and nothing here attaches a number to it."""
        found = recommend(_issue(), [Proposed(DocumentKind.BANK_STATEMENT, proves="Payment.")])
        assert isinstance(found, Recommendation)
        assert not hasattr(found, "confidence")
        assert "%" not in found.because
