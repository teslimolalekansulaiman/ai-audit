"""The second round reassesses the first round's issues rather than replacing them.

§7 and §8 of the implementation specification, and the three acceptance tests
in §17 that turn on them:

    Round 2 reassessment          Existing issue shows what changed from Round 1
    Proposed finding              Does not become confirmed until the auditor
                                  clicks confirm
    Further evidence still needed Outcome shows Outstanding / More Evidence
                                  Required; no automatic Round 3

The middle one is the guarantee everything else hangs off. An engine that can
reach CONFIRMED_FINDING on its own has replaced the auditor with a heuristic,
and the whole platform is then a machine that decides tax positions. The
derivation is written so that it cannot: `_outcome` returns one of three
values, and the two an auditor alone may reach are applied from a recorded
decision afterwards. That is pinned below, deliberately, against the
implementation rather than against its output.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.investigation.enums import (
    AUDITOR_ONLY_OUTCOMES,
    AuditorDecision,
    EvidenceStatus,
    FlagStatus,
    IssueOutcome,
    LifecycleTransition,
    RecommendedOutcome,
    RequestItemStatus,
    ResponseState,
    Severity,
)
from app.investigation.reassessment import EvidenceSeen, reassess

pytestmark = pytest.mark.anyio


@dataclass
class FakeFlag:
    id: uuid.UUID
    flag_code: str
    title: str


@dataclass
class FakeState:
    """Only the fields the reassessment reads."""

    records_affected: int
    amount_affected: Decimal | None = None
    vat_impact: Decimal | None = None
    transition: LifecycleTransition = LifecycleTransition.NEW
    status: FlagStatus = FlagStatus.OPEN
    severity: Severity = Severity.HIGH
    evidence_status: EvidenceStatus = EvidenceStatus.AVAILABLE


@dataclass
class FakeDecision:
    decision: AuditorDecision
    decided_by: str = "Sara Al-Juhani"
    rationale: str = ""


def flag(code: str = "INPUT-VAT-DEDUCTIBILITY") -> FakeFlag:
    return FakeFlag(id=uuid.uuid4(), flag_code=code, title="Input VAT deductibility requires confirmation")


def state(
    records: int,
    amount: str | None = "10000.00",
    transition: LifecycleTransition = LifecycleTransition.UNCHANGED,
) -> FakeState:
    return FakeState(
        records_affected=records,
        amount_affected=Decimal(amount) if amount is not None else None,
        transition=transition,
    )


def answered(missing: tuple[str, ...] = ()) -> EvidenceSeen:
    return EvidenceSeen(
        kind_label="Purchase invoices",
        response_state=ResponseState.RECEIVED if not missing else ResponseState.PARTIAL,
        status=RequestItemStatus.RECEIVED if not missing else RequestItemStatus.OUTSTANDING,
        missing=missing,
    )


def unanswered() -> EvidenceSeen:
    return EvidenceSeen(
        kind_label="Purchase invoices",
        response_state=ResponseState.NOT_RECEIVED,
        status=RequestItemStatus.OUTSTANDING,
    )


class TestTheEngineCannotConfirmItsOwnFinding:
    """§8: CONFIRMED_FINDING and NO_FINDING are the auditor's alone."""

    @pytest.mark.parametrize(
        "records,transition,evidence",
        [
            (0, LifecycleTransition.RESOLVED, ()),
            (12, LifecycleTransition.UNCHANGED, ()),
            (12, LifecycleTransition.UNCHANGED, (answered(),)),
            (12, LifecycleTransition.EVIDENCE_INSUFFICIENT, (answered(("PI-1",)),)),
            (5, LifecycleTransition.PARTIALLY_RESOLVED, (unanswered(),)),
            (3, LifecycleTransition.NEW, ()),
        ],
    )
    def test_no_arrangement_of_the_facts_reaches_an_auditor_only_outcome(self, records, transition, evidence):
        result = reassess(flag(), state(records, transition=transition), state(20), evidence)
        assert result.outcome not in AUDITOR_ONLY_OUTCOMES

    def test_the_engine_proposes_and_says_so(self):
        """A complete answer that did not make the population go away."""
        result = reassess(flag(), state(12), state(12), (answered(),))
        assert result.outcome is IssueOutcome.PROPOSED_FINDING
        assert result.recommended is RecommendedOutcome.PROPOSE_FINDING
        assert result.settled_by_auditor is False

    def test_confirming_is_what_makes_it_a_finding(self):
        result = reassess(
            flag(),
            state(12),
            state(12),
            (answered(),),
            FakeDecision(AuditorDecision.CONFIRM_FINDING),
        )
        assert result.outcome is IssueOutcome.CONFIRMED_FINDING
        assert result.settled_by_auditor is True
        assert result.decided_by == "Sara Al-Juhani"

    def test_and_rejecting_it_is_what_makes_it_none(self):
        result = reassess(
            flag(),
            state(12),
            state(12),
            (answered(),),
            FakeDecision(AuditorDecision.ACCEPT_EXPLANATION),
        )
        assert result.outcome is IssueOutcome.NO_FINDING

    def test_the_auditor_outranks_the_engines_own_reading(self):
        """The engine would clear this; the auditor confirmed it instead."""
        result = reassess(
            flag(),
            state(0, transition=LifecycleTransition.RESOLVED),
            state(20),
            (),
            FakeDecision(AuditorDecision.CONFIRM_FINDING),
        )
        assert result.recommended is RecommendedOutcome.CLEAR_ISSUE
        assert result.outcome is IssueOutcome.CONFIRMED_FINDING


class TestWhatChanged:
    """§17: the existing issue shows what changed from Round 1."""

    def test_a_new_issue_says_it_is_new(self):
        result = reassess(flag(), state(9, transition=LifecycleTransition.NEW), None)
        assert result.first_seen
        assert "first time" in result.what_changed
        assert "9 transaction(s)" in result.what_changed

    def test_a_reduced_population_is_counted_both_ways(self):
        result = reassess(
            flag(),
            state(12, "4000.00", LifecycleTransition.PARTIALLY_RESOLVED),
            state(55, "20000.00"),
            (answered(),),
        )
        assert "43 of 55 transaction(s) are accounted for" in result.what_changed
        assert "12 remain" in result.what_changed

    def test_and_the_money_that_went_with_them(self):
        result = reassess(
            flag(),
            state(12, "4000.00", LifecycleTransition.PARTIALLY_RESOLVED),
            state(55, "20000.00"),
        )
        assert result.delta.amount_cleared == Decimal("16000.00")
        # Grouped, as every other amount the product puts in front of a person
        # is. This sentence is read beside figures that are, and one number in
        # a different convention reads as a different kind of quantity.
        assert "SAR 16,000.00" in result.what_changed

    def test_an_issue_nothing_touched_says_that_rather_than_going_quiet(self):
        result = reassess(flag(), state(12), state(12), (unanswered(),))
        assert "Unchanged" in result.what_changed
        assert "nothing received has reduced it" in result.what_changed

    def test_an_issue_nobody_was_asked_about_says_so_differently(self):
        """Not the same statement: one is a taxpayer who did not answer."""
        result = reassess(flag(), state(12), state(12), ())
        assert "nothing was asked for" in result.what_changed

    def test_a_fully_cleared_issue_accounts_for_everything(self):
        result = reassess(flag(), state(0, "0.00", LifecycleTransition.RESOLVED), state(30, "9000.00"))
        assert "Cleared" in result.what_changed
        assert "all 30 transaction(s)" in result.what_changed

    def test_it_reports_how_many_requests_came_back(self):
        result = reassess(flag(), state(12), state(12), (answered(), unanswered()))
        assert "1 of 2 request(s)" in result.what_changed

    def test_and_carries_the_previous_status_for_the_delta(self):
        previous = state(20)
        previous.status = FlagStatus.EVIDENCE_REQUIRED
        result = reassess(flag(), state(12), previous)
        assert result.previous_status == "EVIDENCE_REQUIRED"


class TestFurtherEvidenceStillNeeded:
    """§17: the outcome says outstanding rather than inventing a third round."""

    def test_an_unanswered_request_leaves_the_issue_outstanding(self):
        result = reassess(flag(), state(12), state(12), (unanswered(),))
        assert result.outcome is IssueOutcome.OUTSTANDING_ISSUE
        assert result.recommended is RecommendedOutcome.MORE_EVIDENCE_REQUIRED

    def test_a_partial_answer_does_too(self):
        result = reassess(flag(), state(12), state(20), (answered(("PI-1", "PI-2")),))
        assert result.outcome is IssueOutcome.OUTSTANDING_ISSUE
        assert result.still_missing == ("PI-1", "PI-2")

    def test_the_uncovered_references_are_named_once_across_requests(self):
        first = answered(("PI-1", "PI-2"))
        second = answered(("PI-2", "PI-3"))
        result = reassess(flag(), state(12), state(20), (first, second))
        assert result.still_missing == ("PI-1", "PI-2", "PI-3")

    def test_an_issue_nobody_asked_about_is_not_a_proposed_finding(self):
        """Nothing was requested, so nothing came back to be sufficient."""
        result = reassess(flag(), state(12), state(12), ())
        assert result.outcome is IssueOutcome.OUTSTANDING_ISSUE


class TestNothingIsInvented:
    def test_no_alternative_explanation_is_produced_in_python(self):
        """Rule 3, and §7's field. A hypothesis about why the anomaly is
        innocent is a claim about a business the file cannot settle."""
        result = reassess(flag(), state(12), state(20), (answered(),))
        assert result.alternative_explanations == ()

    def test_nothing_carries_a_model_confidence(self):
        """Decision D3, again: a recommendation and a reason, not a rating."""
        result = reassess(flag(), state(12), state(20), (answered(),))
        assert not hasattr(result, "confidence")

    def test_an_absent_amount_produces_no_arithmetic(self):
        result = reassess(flag(), state(12, None), state(20, None))
        assert result.delta.amount_cleared is None
        assert "SAR" not in result.what_changed


class TestThroughTheApi:
    """The same guarantees, driven through a real second round.

    The unit tests above pin the derivation; these pin that a round actually
    produces it - that the issues in round 2 are the round 1 issues rather than
    a new list, and that each carries its delta.
    """

    async def test_round_one_has_nothing_to_compare_against(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        assert view["reassessments"], "every issue should be reassessed, even in round 1"
        assert all(r["first_seen"] for r in view["reassessments"])
        assert all("first time" in r["what_changed"] for r in view["reassessments"])

    async def test_round_two_reassesses_the_same_issues(self, client, investigated):
        """§7: not a disconnected new set. The flag ids must be the same ones."""
        first = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        before = {r["flag_id"] for r in first["reassessments"]}

        second = await client.post(
            f"/api/cases/{investigated}/investigation/rounds", json={"trigger": "ENHANCED"}
        )
        assert second.status_code == 201, second.text

        after_view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        after = {r["flag_id"] for r in after_view["reassessments"]}
        assert after & before, "round 2 raised an entirely new set of issues"
        assert after_view["round_number"] == 2

    async def test_and_each_one_carries_what_changed(self, client, investigated):
        await client.post(f"/api/cases/{investigated}/investigation/rounds", json={"trigger": "ENHANCED"})
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        carried = [r for r in view["reassessments"] if not r["first_seen"]]
        assert carried, "nothing carried forward from round 1"
        assert all(r["what_changed"] for r in carried)
        assert all(r["previous_status"] for r in carried)

    async def test_no_issue_is_confirmed_by_running_a_round(self, client, investigated):
        """§17: a proposed finding does not become confirmed on its own."""
        await client.post(f"/api/cases/{investigated}/investigation/rounds", json={"trigger": "ENHANCED"})
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        outcomes = {r["outcome"] for r in view["reassessments"]}
        assert "CONFIRMED_FINDING" not in outcomes
        assert "NO_FINDING" not in outcomes

    async def test_confirming_one_changes_its_outcome_and_nothing_else(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        target = view["reassessments"][0]["flag_id"]

        recorded = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{target}/decision",
            json={
                "decision": "CONFIRM_FINDING",
                "rationale": "The invoices do not support recovery.",
                "decided_by": "Sara Al-Juhani",
            },
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert recorded.status_code in (200, 201), recorded.text

        after = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        confirmed = [r for r in after["reassessments"] if r["outcome"] == "CONFIRMED_FINDING"]
        assert [r["flag_id"] for r in confirmed] == [target]
        assert confirmed[0]["settled_by_auditor"] is True
        assert confirmed[0]["decided_by"] == "s.aljuhani@zatca.test"
