"""The investigator sees the books, proposes relationships, and frames without explaining.

It was shown a trial balance as "19 account(s)". It could not see that a company
declaring no sales was capitalising hundreds of millions into work in progress,
or that the lender whose interest sat on the exempt listing carried a balance
of nearly two billion - and none of its tools read an account. Now:

- the brief sets out the books, account by account, with whose word each role
  rests on, and totals them by role with confirmed and proposed kept apart;
- a look at the trial balance answers questions about one corner of it;
- the report can propose a relationship between documents - either side
  summing several - which is filed for the auditor to confirm and measured by
  the engine, never by the model;
- a fact that frames the case stands only on evidence it cites, and names the
  question it leads to rather than explaining anything.

Every shape here is synthetic: the class of case, not the case it was seen in.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

import app.llm.service as llm_service
from app.ai import case_investigator as ci
from app.ai.context import CaseContext, CaseFacts, DocumentFacts, _reconciliation_sentence
from app.ai.tools import Capability, ToolContext, invoke
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation import books, case_brief
from app.investigation.case_investigation import _relate
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    ProbeOrigin,
    ProbeState,
    ReconciliationStatus,
    RoleSource,
)
from app.investigation.models import CaseAccountRole, CaseProbe, Dataset, LedgerAccount
from app.llm import LLMService
from app.llm.types import CompletionResult
from app.models import AuditCase, CaseDocument, Taxpayer
from app.probes.spec import ProbeOrigin as SpecOrigin

from .spec_fixtures import account, case, ledger

D = Decimal


# ------------------------------------------------------------------ the books
def _chart():
    return [
        account("1500", "Work in progress", debit=D("900.00"), role=AccountRole.WORK_IN_PROGRESS),
        account("1510", "Site costs", debit=D("100.00"), proposed=AccountRole.WORK_IN_PROGRESS),
        account("2600", "Lender A", credit=D("700.00"), proposed=AccountRole.LOANS_AND_BORROWINGS),
        account("9999", "Sundry", debit=D("5.00")),
    ]


class TestWhoseWordARoleRestsOn:
    def test_confirmed_proposed_and_neither(self):
        confirmed, proposed, loan, sundry = _chart()
        assert books.standing(confirmed) == (AccountRole.WORK_IN_PROGRESS, books.Standing.CONFIRMED)
        assert books.standing(proposed) == (AccountRole.WORK_IN_PROGRESS, books.Standing.PROPOSED)
        assert books.standing(sundry) == (None, books.Standing.NONE)

    def test_a_round_told_to_proceed_on_proposals_still_says_they_are_proposals(self):
        taken = account("2600", "Lender A", credit=D("700.00"), role=AccountRole.LOANS_AND_BORROWINGS)
        taken.settled = False
        assert books.standing(taken) == (AccountRole.LOANS_AND_BORROWINGS, books.Standing.PROPOSED)

    def test_said_in_words(self):
        assert books.described(AccountRole.LOANS_AND_BORROWINGS, books.Standing.PROPOSED) == (
            "proposed as Loans and borrowings, not confirmed"
        )
        assert books.described(None, books.Standing.NONE) == "no role proposed or confirmed"


class TestTotalsByRole:
    def test_confirmed_and_proposed_are_never_one_total(self):
        """A total mixing them would read as the books' when part of it is a reading."""
        found = {(total.role, total.held): total for total in books.totals_by_role(_chart())}
        confirmed = found[(AccountRole.WORK_IN_PROGRESS, books.Standing.CONFIRMED)]
        proposed = found[(AccountRole.WORK_IN_PROGRESS, books.Standing.PROPOSED)]
        assert (confirmed.accounts, confirmed.debits) == (1, D("900.00"))
        assert (proposed.accounts, proposed.debits) == (1, D("100.00"))
        assert proposed.label == "Capital work in progress, proposed and not confirmed"

    def test_a_balance_lands_on_its_side(self):
        (loans,) = [
            total
            for total in books.totals_by_role(_chart())
            if total.role is AccountRole.LOANS_AND_BORROWINGS
        ]
        assert "closing 700.00 Cr" in loans.figures()


# ------------------------------------------------------------------ the brief
class TestTheBriefCarriesTheBooks:
    def test_each_account_with_its_code_its_standing_and_its_figures(self):
        text = case_brief._books(case(books=ledger(_chart())))
        assert "[2600] Lender A: proposed as Loans and borrowings, not confirmed." in text
        assert "[1500] Work in progress: confirmed by the auditor as Capital work in progress." in text
        assert "[9999] Sundry: no role proposed or confirmed." in text
        assert "Debits in the period 900.00" in text

    def test_and_the_totals_by_role(self):
        text = case_brief._books(case(books=ledger(_chart())))
        assert "- Loans and borrowings, proposed and not confirmed, 1 account(s): " in text
        assert (
            "4 account(s): 1 confirmed by the auditor, 2 proposed and not confirmed, 1 with no role" in text
        )

    def test_a_long_chart_names_its_largest_and_counts_the_rest(self, monkeypatch):
        monkeypatch.setattr(case_brief, "ACCOUNTS_SHOWN", 2)
        text = case_brief._books(case(books=ledger(_chart())))
        assert "[1500]" in text and "[2600]" in text
        assert "[9999]" not in text.split("Totals by role")[0]
        assert "and 2 smaller account(s)" in text

    def test_no_books_no_section(self):
        assert case_brief._books(case()) == ""


# ----------------------------------------------------------- the reconciliation
class TestWhatTheInvestigatorIsToldAComparisonShows:
    def test_a_held_comparison_says_what_the_proposals_would_give_as_that(self):
        from types import SimpleNamespace

        record = SimpleNamespace(
            label="The input VAT control account against the return",
            declared=None,
            reconstructed=None,
            unexplained=None,
            explained=D("0.00"),
            status=ReconciliationStatus.NOT_COMPARABLE,
            note="",
            position={
                "on_proposed_roles": {
                    "declared": "1500.00",
                    "reconstructed": "1200.00",
                    "difference": "300.00",
                    "declared_source": "VAT return, input VAT boxes",
                    "reconstructed_source": "Trial balance",
                    "accounts": [{"reference": "7700 Tax", "role": "Input VAT control"}],
                }
            },
        )
        sentence = _reconciliation_sentence(record)
        assert sentence.startswith("The input VAT control account against the return is held")
        assert "7700 Tax as Input VAT control" in sentence and "300.00 apart" in sentence
        assert "concludes nothing" in sentence

    def test_a_difference_in_the_ordinary_direction_is_not_said_to_reconcile(self):
        """It said "reconciles once 0.00 of known reconciling items is allowed" of a
        register 184 million above the declarations."""
        from types import SimpleNamespace

        record = SimpleNamespace(
            label="Import declarations against the purchase register",
            declared=D("1000.00"),
            reconstructed=D("10.00"),
            unexplained=D("990.00"),
            explained=D("0.00"),
            status=ReconciliationStatus.EXPLAINED,
            note="A register above the declarations holds what was bought at home as well.",
            position={},
        )
        sentence = _reconciliation_sentence(record)
        assert "reconciles" not in sentence
        assert "990.00 apart, in the direction that is not a question" in sentence


# ------------------------------------------------------------- the report
def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2031-00001",
            taxpayer_name="Example Builder",
            tax_identification_number="3009999999",
            period_from=date(2025, 1, 1),
            period_to=date(2025, 3, 31),
            status="UNDER_AUDIT",
            creation_reason="Refund claim",
        ),
        documents=DocumentFacts(),
    )


BRIEF = "- [1500] Work in progress: proposed as Capital work in progress, not confirmed. Debits 900.00."


def _scripted(monkeypatch, replies: list[dict]) -> None:
    queue = list(replies)

    async def complete(self, *, role, messages, context=None, **kwargs):
        agent = context.agent if context else ""
        payload = queue.pop(0) if agent == ci.AGENT and queue else {"stand_in": True}
        return CompletionResult(text=json.dumps(payload), model="scripted")

    monkeypatch.setattr(llm_service.LLMService, "complete", complete)


async def _investigate(monkeypatch, report: dict, *, told_twice: bool = False) -> ci.Inquiry:
    """One look, then the report - sent again after a correction where a test needs it."""
    look = {
        "looks": [{"tool": "check_arithmetic", "arguments": {"expression": "900.00 - 400.00"}, "why": "-"}]
    }
    _scripted(monkeypatch, [look, {"report": report}, *([{"report": report}] if told_twice else [])])
    return await ci.investigate(
        LLMService(),
        ToolContext(session=None, case_id=None),
        context=_context(),
        brief=BRIEF,
        case_ref="VAT-2031-00001",
        round_number=1,
    )


def _spec(**overrides) -> dict:
    spec = {
        "dataset": "TRIAL_BALANCE",
        "shape": "COMPARE",
        "measure": "period_debit",
        "where": [{"field": "gl_account_code", "op": "eq", "value": "1500"}],
        "against": {
            "dataset": "PURCHASE_REGISTER",
            "measure": "amount_excl_vat",
            "plus": [{"dataset": "CUSTOMS_IMPORT", "measure": "customs_value"}],
        },
    }
    return {**spec, **overrides}


def _relationship(**overrides) -> dict:
    found = {
        "title": "What was capitalised against what was bought",
        "question": "Do the purchases and imports account for the work in progress added?",
        "why": "The books add 900.00 to work in progress.",
        "spec": _spec(),
    }
    return {**found, **overrides}


@pytest.mark.asyncio
class TestTheReportProposesRelationships:
    async def test_one_is_carried_as_the_engine_will_run_it(self, monkeypatch):
        inquiry = await _investigate(monkeypatch, {"summary": "", "relationships": [_relationship()]})
        (found,) = inquiry.relationships
        assert found.probe.origin is SpecOrigin.MODEL_PROPOSED
        assert [side.dataset for side in found.probe.against.populations] == [
            DatasetKind.PURCHASE_REGISTER,
            DatasetKind.CUSTOMS_IMPORT,
        ]
        assert (
            "against amount excl vat of purchase register, plus customs value" in found.as_dict()["measures"]
        )

    async def test_a_relationship_that_compares_nothing_is_refused_by_name(self, monkeypatch):
        spec = _spec(shape="SUM", against=None)
        inquiry = await _investigate(
            monkeypatch, {"summary": "", "relationships": [_relationship(spec=spec)]}
        )
        assert inquiry.relationships == []
        assert inquiry.withheld == 1
        assert (
            "could not be run as written" in inquiry.withheld_because or "COMPARE" in inquiry.withheld_because
        )

    async def test_a_column_the_document_does_not_carry_is_refused(self, monkeypatch):
        spec = _spec(against={"dataset": "BANK_STATEMENT", "measure": "customs_value"})
        inquiry = await _investigate(
            monkeypatch, {"summary": "", "relationships": [_relationship(spec=spec)]}
        )
        assert inquiry.relationships == []
        assert "could not be run as written" in inquiry.withheld_because

    async def test_the_same_two_sides_proposed_twice_are_one_relationship(self, monkeypatch):
        twice = [_relationship(), _relationship(title="The same, in other words")]
        inquiry = await _investigate(monkeypatch, {"summary": "", "relationships": twice})
        assert len(inquiry.relationships) == 1

    async def test_a_figure_in_its_reasons_is_held_to_the_same_rule(self, monkeypatch):
        invented = _relationship(why="The books add 900.00, which is 123,456.78 more than was bought.")
        inquiry = await _investigate(
            monkeypatch, {"summary": "", "relationships": [invented]}, told_twice=True
        )
        assert inquiry.relationships == []
        assert inquiry.withheld == 1
        assert "the relationship 'What was capitalised against what was bought'" in inquiry.withheld_because


@pytest.mark.asyncio
class TestAFramingFactStandsOnItsEvidence:
    async def test_it_carries_what_shows_it_and_the_question_it_raises(self, monkeypatch):
        hypothesis = {
            "title": "Work in progress added beyond what was bought",
            "nature": "UNEXPLAINED_DIFFERENCE",
            "statement": "The books add 900.00 to work in progress.",
            "evidence": [{"look": "BRIEF", "shows": "Debits 900.00."}],
        }
        fact = {
            "fact": "The books read like a project under construction.",
            "evidence": [{"look": "BRIEF", "shows": "Work in progress carries the period's debits."}],
            "raises": "Work in progress added beyond what was bought",
        }
        inquiry = await _investigate(
            monkeypatch, {"summary": "", "hypotheses": [hypothesis], "context": [fact]}
        )
        (framing,) = inquiry.context
        assert framing.evidence == (("BRIEF", "Work in progress carries the period's debits."),)
        assert framing.raises == "Work in progress added beyond what was bought"

    async def test_a_fact_citing_nothing_is_not_recorded(self, monkeypatch):
        inquiry = await _investigate(
            monkeypatch,
            {"summary": "", "context": ["The business builds things.", {"fact": "So it is fine."}]},
        )
        assert inquiry.context == []
        assert inquiry.withheld == 2
        assert "cited nothing it was shown" in inquiry.withheld_because

    async def test_raising_a_question_nobody_raised_raises_nothing(self, monkeypatch):
        fact = {
            "fact": "A project.",
            "evidence": [{"look": "L1", "shows": "500.00"}],
            "raises": "Not a title",
        }
        inquiry = await _investigate(monkeypatch, {"summary": "", "context": [fact]})
        assert inquiry.context[0].raises == ""


# ------------------------------------------------------------- on a case
_SERIAL = [0]


async def _case(session) -> AuditCase:
    _SERIAL[0] += 1
    serial = _SERIAL[0]
    taxpayer = Taxpayer(
        name=f"Books {serial}",
        tin=f"30099{serial:05d}",
        vat_number=f"30099{serial:05d}00003",
        contact_phone="+966500000006",
        contact_address="Dammam",
        email=f"books{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2031-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="The investigator reads the books",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _chart_on(session, case: AuditCase) -> None:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.TRIAL_BALANCE,
        filename="tb.xlsx",
        content_type="application/octet-stream",
        size_bytes=1,
        sha256=uuid.uuid4().hex,
        data=b"x",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=DatasetKind.TRIAL_BALANCE,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=3,
    )
    session.add(dataset)
    await session.flush()
    rows = [
        ("2600", "Lender A", None, D("700.00"), AccountRole.LOANS_AND_BORROWINGS),
        ("2610", "Lender B", None, D("50.00"), AccountRole.LOANS_AND_BORROWINGS),
        ("1500", "Work in progress", D("900.00"), None, AccountRole.WORK_IN_PROGRESS),
    ]
    for number, (code, name, debit, credit, proposed) in enumerate(rows, start=1):
        session.add(
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=number,
                gl_account_code=code,
                account_name=name,
                period_debit=debit or D("0.00"),
                period_credit=credit or D("0.00"),
                closing_debit=debit,
                closing_credit=credit,
                raw={},
            )
        )
        session.add(
            CaseAccountRole(
                case_id=case.id,
                dataset_id=dataset.id,
                account_code=code,
                account_name=name,
                proposed_role=proposed,
                proposed_from=RoleSource.MODEL,
                proposed_reason="Read from the name and the figures.",
            )
        )
    await session.flush()


@pytest.mark.anyio
class TestTheTrialBalanceLook:
    async def test_a_role_answers_with_its_proposals_said_as_proposals(self, session):
        case = await _case(session)
        await _chart_on(session, case)
        call = await invoke(
            ToolContext(session=session, case_id=case.id),
            Capability.INVESTIGATOR,
            "trial_balance",
            {"role": "LOANS_AND_BORROWINGS"},
        )
        assert call.ok, call.error
        assert [row["code"] for row in call.result["accounts"]] == ["2600", "2610"]
        assert {row["role_is"] for row in call.result["accounts"]} == {"proposed, not confirmed"}
        assert call.result["totals_of_matched"]["period_credit"] == "750.00"
        assert call.result["totals_of_matched"]["closing_side"] == "Cr"

    async def test_the_totals_are_of_everything_matched_not_only_what_is_listed(self, session):
        case = await _case(session)
        await _chart_on(session, case)
        call = await invoke(
            ToolContext(session=session, case_id=case.id),
            Capability.INVESTIGATOR,
            "trial_balance",
            {"side": "credit", "limit": 1},
        )
        assert call.result["matched"] == 2 and call.result["returned"] == 1
        assert call.result["totals_of_matched"]["period_credit"] == "750.00"

    async def test_text_in_the_code_or_name(self, session):
        case = await _case(session)
        await _chart_on(session, case)
        call = await invoke(
            ToolContext(session=session, case_id=case.id),
            Capability.INVESTIGATOR,
            "trial_balance",
            {"contains": "lender b"},
        )
        assert [row["code"] for row in call.result["accounts"]] == ["2610"]

    async def test_a_role_that_is_not_one_is_refused(self, session):
        case = await _case(session)
        await _chart_on(session, case)
        call = await invoke(
            ToolContext(session=session, case_id=case.id),
            Capability.INVESTIGATOR,
            "trial_balance",
            {"role": "LOANS"},
        )
        assert not call.ok


@pytest.mark.anyio
class TestAProposedRelationshipIsFiledForTheAuditor:
    def _inquiry(self) -> ci.Inquiry:
        relationship, _ = ci._relationship(_relationship())
        return ci.Inquiry(relationships=[relationship])

    async def _stored(self, session, case) -> CaseProbe:
        return (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case.id))).scalar_one()

    async def test_filed_as_a_proposal_and_never_as_a_confirmation(self, session):
        case = await _case(session)
        (filed,) = await _relate(session, case.id, self._inquiry())
        assert filed["new"] is True and filed["state"] == ProbeState.PROPOSED.value
        stored = await self._stored(session, case)
        assert stored.origin is ProbeOrigin.MODEL_PROPOSED
        assert stored.proposed_by == "case investigator"

    async def test_proposed_again_it_is_the_one_already_filed(self, session):
        case = await _case(session)
        await _relate(session, case.id, self._inquiry())
        (again,) = await _relate(session, case.id, self._inquiry())
        assert again["new"] is False

    async def test_one_the_auditor_set_aside_stays_set_aside(self, session):
        case = await _case(session)
        await _relate(session, case.id, self._inquiry())
        record = await self._stored(session, case)
        record.status = ProbeState.DISMISSED
        await session.flush()
        (again,) = await _relate(session, case.id, self._inquiry())
        assert again["new"] is False and again["state"] == ProbeState.DISMISSED.value
