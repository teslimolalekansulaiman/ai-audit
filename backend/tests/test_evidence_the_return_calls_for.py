"""What the return declares, and the evidence each line of it needs.

A case holding only the return used to propose nothing: evidence was planned
from open issues, and with no registers there are none. The return is a list of
populations, each tested against its own document, and which document is
structure - exports are tested against export declarations whoever made them.
So the dependency is worked out from the line, in Python; whether the document
is actually needed on this case is the investigator's to weigh; and what is
asked is the auditor's.

What these hold it to:

- one population per line of the return, the box's lines kept apart;
- a nil line is listed and asked about by nobody;
- the priority is the tax that turns on the line against materiality, and
  below a quarter of materiality nothing is asked;
- one request per document, carrying every line it serves, and nothing asked
  for that the case holds or is waiting on;
- the investigator decides about candidates the brief listed and nothing
  else, with a reason, and its figures are checked like any other.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

from app.ai import case_investigator as ci
from app.ai.context import CaseContext, CaseFacts, DocumentFacts
from app.domain.documents import DocumentKind
from app.investigation import return_evidence as evidence
from app.investigation.enums import Priority
from tests.return_fixtures import CONSISTENT, changed, view


def _assessed(rows=None):
    return evidence.assess(view(rows), when=date(2025, 3, 31))


def _by_key(assessment) -> dict[str, evidence.Population]:
    return {population.key: population for population in assessment.populations}


class TestEachLineIsAPopulation:
    def test_the_lines_of_one_box_are_assessed_apart(self):
        found = _by_key(_assessed())

        assert found["1.1"].treatment is evidence.Treatment.STANDARD
        assert found["1.2"].treatment is evidence.Treatment.REDUCED_RATE
        assert found["1.3"].treatment is evidence.Treatment.GOVERNMENT

    def test_a_nil_line_is_listed_and_not_assessed(self):
        assessment = _assessed()

        assert "4 Exports" in assessment.nil
        assert "4" not in _by_key(assessment)
        documents = {need.document for population in assessment.populations for need in population.needs}
        assert DocumentKind.TAXPAYER_EXPORTS not in documents
        assert DocumentKind.REVERSE_CHARGE_PURCHASES not in documents

    def test_materiality_is_the_lower_of_the_figure_and_the_share_of_sales(self):
        assessment = _assessed()

        # 0.5% of 210,000.00 of sales declared, under the SAR 50,000 ceiling.
        assert assessment.materiality == Decimal("1050.00")
        assert "210,000.00" in assessment.materiality_basis

    def test_a_relief_is_at_stake_for_the_tax_it_would_otherwise_carry(self):
        zero_rated = _by_key(_assessed())["3"]

        assert zero_rated.at_stake == Decimal("4500.00")
        assert "standard rate" in zero_rated.at_stake_basis

    def test_the_reduced_rate_is_at_stake_for_the_difference_it_makes(self):
        assert _by_key(_assessed())["1.2"].at_stake == Decimal("2000.00")

    def test_a_purchase_claiming_no_tax_is_never_asked_about_above_medium(self):
        exempt_purchases = _by_key(_assessed())["11"]

        assert exempt_purchases.priority is Priority.MEDIUM

    def test_below_a_quarter_of_materiality_nothing_is_asked(self):
        rows = changed(changed(CONSISTENT, "11", amount=1000.00), "12", amount=101000.00)
        small = _by_key(_assessed(rows))["11"]

        # 150.00 at stake against a quarter of 1,050.00.
        assert small.priority is None
        assert evidence.plan(_assessed(rows), evidence.Availability()) is not None
        assert DocumentKind.EXEMPT_PURCHASES not in {
            entry.document for entry in evidence.plan(_assessed(rows), evidence.Availability())
        }

    def test_exempt_supplies_beside_input_tax_call_for_the_apportionment(self):
        exempt = _by_key(_assessed())["5"]

        assert DocumentKind.ADJUSTMENT_SCHEDULE in {need.document for need in exempt.needs}

    def test_an_adjustment_is_a_population_of_its_own(self):
        rows = changed(CONSISTENT, "1.1", adjustment=-20000.00)
        adjusted = _by_key(_assessed(rows))["adj:1.1"]

        assert adjusted.treatment is evidence.Treatment.SALES_ADJUSTMENT
        assert DocumentKind.CREDIT_NOTE in {need.document for need in adjusted.needs}

    def test_a_refund_raises_the_purchase_side_and_asks_whether_it_was_paid(self):
        rows = changed(CONSISTENT, "13", vat=-1500.00)
        rows = changed(rows, "16", vat=-1500.00)
        rows = changed(rows, "7.1", amount=160000.00, vat=24000.00)
        rows = changed(rows, "12", amount=205000.00, vat=30000.00)
        found = _by_key(_assessed(rows))

        assert found["7.1"].priority is Priority.CRITICAL
        assert found["16"].treatment is evidence.Treatment.REFUND
        assert DocumentKind.BANK_STATEMENT in {need.document for need in found["16"].needs}

    def test_the_books_and_the_money_where_tax_is_declared(self):
        position = _by_key(_assessed())["position"]

        assert {need.document for need in position.needs} == {
            DocumentKind.TRIAL_BALANCE,
            DocumentKind.BANK_STATEMENT,
        }


class TestOneRequestPerDocument:
    def test_a_document_is_asked_for_once_with_every_line_it_serves(self):
        planned = {entry.document: entry for entry in evidence.plan(_assessed(), evidence.Availability())}

        sales = planned[DocumentKind.SALES_REGISTER]
        assert {population.key for population in sales.populations} == {"1.1", "1.2", "1.3", "3", "5"}
        assert sales.priority is Priority.HIGH

    def test_what_the_case_holds_is_not_asked_for(self):
        held = evidence.Availability(held={DocumentKind.SALES_REGISTER: "Sales register is on the case."})
        planned = {entry.document for entry in evidence.plan(_assessed(), held)}

        assert DocumentKind.SALES_REGISTER not in planned
        assert DocumentKind.PURCHASE_REGISTER in planned

    def test_what_is_asked_for_and_outstanding_is_not_asked_for_again(self):
        waiting = evidence.Availability(outstanding={DocumentKind.PURCHASE_REGISTER: "Asked for in REQ-001."})
        planned = {entry.document for entry in evidence.plan(_assessed(), waiting)}

        assert DocumentKind.PURCHASE_REGISTER not in planned

    def test_the_assessment_says_where_the_case_stands_on_each_document(self):
        held = evidence.Availability(held={DocumentKind.SALES_REGISTER: "Sales register is on the case."})
        stored = evidence.as_json(_assessed(), held)
        standard = next(entry for entry in stored["populations"] if entry["key"] == "1.1")

        assert standard["needs"] == [
            {
                "document": "SALES_REGISTER",
                "label": standard["needs"][0]["label"],
                "procedure": standard["needs"][0]["procedure"],
                "state": "HELD",
                "note": "Sales register is on the case.",
                "weighed": False,
                "why": "",
            }
        ]

    def test_a_document_set_aside_is_recorded_with_its_reason(self):
        stored = evidence.as_json(
            _assessed(),
            evidence.Availability(),
            decisions={"1.3|CONTRACT": {"required": False, "why": "Framework terms are on the case."}},
        )
        government = next(entry for entry in stored["populations"] if entry["key"] == "1.3")
        contract = next(need for need in government["needs"] if need["document"] == "CONTRACT")

        assert contract["state"] == "SET_ASIDE"
        assert contract["why"] == "Framework terms are on the case."


# ------------------------------------------------------- the investigator
def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        documents=DocumentFacts(),
    )


BRIEF = (
    "Evidence the return's lines call for\n"
    "- [1.3] Supplies to government bodies: value SAR 50,000.00; VAT SAR 7,500.00.\n"
    "    candidate 1.3|SALES_REGISTER: Sales register\n"
    "    candidate 1.3|CONTRACT: Contracts"
)
CANDIDATES = frozenset({"1.3|SALES_REGISTER", "1.3|CONTRACT"})
POPULATIONS = frozenset({"1.3"})


def _accepted(evidence: dict):
    accepted, _ = ci._accept(
        {"summary": "", "evidence": evidence},
        [],
        context=_context(),
        brief=BRIEF,
        candidates=CANDIDATES,
        populations=POPULATIONS,
    )
    return accepted


class TestTheInvestigatorWeighsTheCandidates:
    def test_a_decision_on_a_listed_candidate_stands(self):
        accepted = _accepted(
            {
                "decisions": [
                    {
                        "candidate": "1.3|CONTRACT",
                        "required": False,
                        "why": "The case already holds the framework agreement.",
                        "priority": None,
                    }
                ]
            }
        )

        (decision,) = accepted.weighing.decisions
        assert (decision.candidate, decision.required, decision.priority) == ("1.3|CONTRACT", False, "")

    def test_a_decision_on_a_document_nothing_proposed_is_refused_by_name(self):
        accepted = _accepted(
            {"decisions": [{"candidate": "4|CUSTOMS_EXPORT", "required": False, "why": "No exports."}]}
        )

        assert accepted.weighing.decisions == []
        assert any("4|CUSTOMS_EXPORT" in reason for reason in accepted.refused)

    def test_setting_a_document_aside_takes_a_reason(self):
        accepted = _accepted({"decisions": [{"candidate": "1.3|CONTRACT", "required": False, "why": ""}]})

        assert accepted.weighing.decisions == []
        assert any("gave no reason" in reason for reason in accepted.refused)

    def test_a_decision_must_say_whether_it_is_required(self):
        accepted = _accepted({"decisions": [{"candidate": "1.3|CONTRACT", "why": "Probably."}]})

        assert accepted.weighing.decisions == []

    def test_a_reason_quoting_a_figure_nobody_computed_is_withheld(self):
        accepted = _accepted(
            {
                "decisions": [
                    {
                        "candidate": "1.3|CONTRACT",
                        "required": True,
                        "why": "The contracts behind 912,345.67 of government sales.",
                        "priority": "HIGH",
                    }
                ]
            }
        )

        assert accepted.weighing.decisions == []
        assert any("1.3|CONTRACT" in withheld for withheld in accepted.withheld)

    def test_evidence_added_for_a_line_stands_with_its_reason(self):
        accepted = _accepted(
            {
                "additional": [
                    {
                        "population": "1.3",
                        "document": "PAYMENT_EVIDENCE",
                        "why": "Government bodies pay through a platform whose receipts show the dates.",
                        "priority": "medium",
                    }
                ]
            }
        )

        (addition,) = accepted.weighing.additions
        assert (addition.document, addition.priority) == (DocumentKind.PAYMENT_EVIDENCE, "MEDIUM")

    def test_evidence_added_for_a_line_the_return_does_not_have_is_refused(self):
        accepted = _accepted(
            {"additional": [{"population": "4", "document": "CUSTOMS_EXPORT", "why": "Exports."}]}
        )

        assert accepted.weighing.additions == []

    def test_an_addition_that_is_already_a_candidate_is_not_a_second_request(self):
        accepted = _accepted(
            {"additional": [{"population": "1.3", "document": "CONTRACT", "why": "The contracts."}]}
        )

        assert accepted.weighing.additions == []

    def test_the_report_keeps_the_weighing(self):
        inquiry = ci.Inquiry()
        ci._fill(
            inquiry,
            _accepted(
                {"decisions": [{"candidate": "1.3|SALES_REGISTER", "required": True, "why": "Needed."}]}
            ),
        )

        kept = json.loads(json.dumps(inquiry.as_dict()))
        assert kept["evidence"]["decisions"][0]["candidate"] == "1.3|SALES_REGISTER"

    def test_planning_is_named_as_planning_to_the_investigator(self):
        assert "planning" in ci._stage(0)
        assert ci._stage(2) == "round 2"
