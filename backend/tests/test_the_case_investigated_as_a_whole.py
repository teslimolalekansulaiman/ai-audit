"""The investigator reads the whole case, explores it, and reports what it found.

A statement whose receipts are a hundred times the declared sales, nearly all
from one party and nearly all paid straight out to another, breaks no rule. The
checks all ran on such a case and the investigation found nothing, because
everything that could raise a question needed somebody to have written it
down first, and the one layer that looked at the totals was shown two of them.

So the investigator is given the case as Python counted it and asks the
platform to measure whatever it wants to know - who the money came from, where
it went, whether it stays - and its report opens questions. What these tests
hold it to is the boundary rather than the reasoning:

- every figure comes from a look or from the brief, and a report quoting one
  that came from neither is sent back once and then withheld;
- the looks read and never write, and are bounded;
- what it reports opens questions at PROPOSED, carrying the evidence, the
  alternatives and what would settle them, and nothing more;
- the bank questions are answered exactly, and their money is never tax.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

import app.llm.service as llm_service
from app.ai import bank_tools
from app.ai import case_investigator as ci
from app.ai.context import CaseContext, CaseFacts, DocumentFacts
from app.ai.guards import check_basis
from app.ai.tools import Capability, ToolContext, tools_for
from app.domain.documents import DocumentKind
from app.llm import LLMService
from app.llm.types import CompletionResult

# ------------------------------------------------------------------ a statement
#: A pass-through: one party pays in, another is paid out the same day, and a
#: few other parties pay in amounts that stay. Synthetic names, because the
#: point is the shape and no taxpayer's file should be what a test proves.
START = date(2024, 1, 1)


def _statement() -> list[bank_tools.Line]:
    lines: list[bank_tools.Line] = []
    balance = Decimal("500.00")
    row = 1
    for day in range(10):
        when = START + timedelta(days=day * 3)
        amount = Decimal("1000000.00") + day * 1000
        balance += amount
        lines.append(
            bank_tools.Line(row, when, "TRANSFER FROM NORTHWIND ACCT 900001", amount, Decimal("0"), balance)
        )
        row += 1
        balance -= amount
        lines.append(bank_tools.Line(row, when, "PAYMENT TO SOUTHPORT REF 77", Decimal("0"), amount, balance))
        row += 1
    for index, party in enumerate(("CUSTOMER EAST شراء بضاعه", "CUSTOMER WEST شراء بضاعه")):
        amount = Decimal("25000.00") * (index + 1)
        balance += amount
        lines.append(
            bank_tools.Line(row, START + timedelta(days=40 + index), party, amount, Decimal("0"), balance)
        )
        row += 1
    return lines


class TestTheStatementIsMeasuredExactly:
    def test_money_is_grouped_by_who_the_narrative_names(self):
        answer = bank_tools.movements(_statement(), group_by="narrative", direction="in")
        top = answer["groups"][0]
        assert top["group"] == "TRANSFER FROM NORTHWIND ACCT 900001"
        assert top["lines"] == 10
        assert top["money_in"] == "10045000.00"

    def test_every_share_is_of_the_whole_statement(self):
        """Whatever was filtered, so a share read off one answer means the same
        as a share read off another."""
        whole = bank_tools.movements(_statement(), contains="900001", direction="in")
        assert whole["matched"]["money_in"] == "10045000.00"
        # 10,045,000 of 10,120,000 received.
        assert whole["matched"]["share_of_money_in"]["percent"] == "99.26"
        assert whole["statement"]["money_in"] == "10120000.00"

    def test_a_name_written_two_ways_is_found_either_way(self):
        """The orthography Arabic writes two ways is folded, nothing else: the
        term the investigator names is found however the bank spelled it."""
        answer = bank_tools.movements(_statement(), contains="شراء بضاعة", direction="in", group_by="none")
        assert answer["matched"]["lines"] == 2

    def test_alternatives_are_searched_together(self):
        answer = bank_tools.movements(_statement(), contains=["EAST", "WEST"], group_by="none")
        assert answer["matched"]["money_in"] == "75000.00"

    def test_what_stays_and_what_passes_through(self):
        pattern = bank_tools.pattern(_statement(), opening=Decimal("500.00"))
        assert pattern["active_days"] == 12
        assert pattern["days_with_money_in_and_out"] == 10
        assert pattern["days_in_matched_by_out"] == 10
        assert pattern["days_matched_exactly"] == 10
        assert pattern["retained"] == "75000.00"
        assert pattern["lowest_balance"] == "500.00"
        assert pattern["equal_and_opposite_pairs"] == 10
        assert pattern["equal_and_opposite_value"] == "10045000.00"
        # A share well under one per cent keeps its digits.
        assert pattern["retained_share_of_money_in"]["percent_fine"] == "0.741"

    def test_a_pair_uses_each_line_once(self):
        """Two credits of one amount against one debit are one pair, not two."""
        lines = [
            bank_tools.Line(1, START, "IN A", Decimal("100.00"), Decimal("0")),
            bank_tools.Line(2, START, "IN B", Decimal("100.00"), Decimal("0")),
            bank_tools.Line(3, START, "OUT", Decimal("0"), Decimal("100.00")),
        ]
        assert bank_tools.pattern(lines)["equal_and_opposite_pairs"] == 1

    def test_a_pair_is_found_by_position_when_rows_repeat(self):
        lines = [
            bank_tools.Line(1, START, "IN", Decimal("100.00"), Decimal("0")),
            bank_tools.Line(1, START, "OUT", Decimal("0"), Decimal("100.00")),
            bank_tools.Line(2, START, "IN", Decimal("100.00"), Decimal("0")),
            bank_tools.Line(2, START, "OUT", Decimal("0"), Decimal("100.00")),
        ]
        assert bank_tools.pattern(lines)["equal_and_opposite_pairs"] == 2

    def test_lines_come_back_largest_first_and_bounded(self):
        sample = bank_tools.sample(_statement(), direction="out", limit=3)
        assert sample["matched"] == 10
        assert [line["money_out"] for line in sample["lines"]] == ["1009000.00", "1008000.00", "1007000.00"]

    def test_a_question_the_tool_cannot_answer_is_refused(self):
        with pytest.raises(ValueError):
            bank_tools.movements(_statement(), group_by="counterparty")

    def test_money_through_an_account_is_never_tax(self):
        """The answers state what their money is, so a sentence calling a
        receipt VAT is refused by the guard rather than read as measured."""
        answer = bank_tools.movements(_statement(), direction="in", group_by="none")
        report = check_basis("The VAT of 10120000.00 was not declared.", _context(), extra=[answer])
        assert not report.clean


# ----------------------------------------------------------- the investigator
def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00077",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=date(2024, 1, 1),
            period_to=date(2024, 3, 31),
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        documents=DocumentFacts(),
    )


BRIEF = (
    "The figures counted from this case:\n"
    "- money in, bank statement: 20,997,200.00 (bank statement)\n"
    "- return, box 6 Total sales: 2,398,931.61 (VAT return)"
)


def _reply(payload: dict) -> CompletionResult:
    return CompletionResult(text=json.dumps(payload), model="scripted")


def scripted(monkeypatch, replies: list[dict], seen: list | None = None) -> None:
    """The investigator's replies in order; any other agent gets the stand-in."""
    queue = list(replies)

    async def complete(self, *, role, messages, context=None, **kwargs):
        agent = context.agent if context else ""
        if seen is not None:
            seen.append((agent, [message.content for message in messages]))
        if agent == ci.AGENT and queue:
            return _reply(queue.pop(0))
        return _reply({"stand_in": True})

    monkeypatch.setattr(llm_service.LLMService, "complete", complete)


def _difference_look() -> dict:
    return {
        "looks": [
            {
                "tool": "check_arithmetic",
                "arguments": {"expression": "20997200.00 - 2398931.61"},
                "why": "How far receipts from customers exceed declared sales.",
            }
        ]
    }


def _hypothesis(**overrides) -> dict:
    found = {
        "title": "Receipts from customers exceed declared sales",
        "nature": "UNEXPLAINED_DIFFERENCE",
        "statement": "Customers paid 20,997,200.00 into the account against 2,398,931.61 of declared sales.",
        "evidence": [{"look": "L1", "shows": "The difference is 18,598,268.39."}],
        "alternatives": ["Advances for supplies made after the period."],
        "would_settle_it": "The sales register and the invoices behind each receipt.",
        "documents": ["SALES_REGISTER", "SALES_INVOICE", "not a document"],
        "at_stake": {"look": "L1", "figure": "18598268.39"},
    }
    return {**found, **overrides}


def _report(*hypotheses: dict, **extra) -> dict:
    return {
        "report": {
            "summary": "Receipts far exceed what was declared.",
            "hypotheses": list(hypotheses),
            "context": [],
            "requests": [
                {
                    "ask": "The sales register with the invoices behind each customer receipt.",
                    "kind": "DOCUMENT",
                    "document": "SALES_REGISTER",
                    "why": "Settles whether the receipts were declared.",
                    "priority": "high",
                    "confidence": "HIGH",
                },
                {
                    "ask": "An explanation of each customer receipt.",
                    "kind": "DOCUMENT",
                    "document": None,
                    "why": "Says what each receipt was for.",
                    "priority": "urgent",
                },
            ],
            **extra,
        }
    }


async def _run(monkeypatch, replies: list[dict], seen: list | None = None) -> tuple[ci.Inquiry, ToolContext]:
    scripted(monkeypatch, replies, seen)
    tools = ToolContext(session=None, case_id=None)
    inquiry = await ci.investigate(
        LLMService(), tools, context=_context(), brief=BRIEF, case_ref="VAT-2026-00077", round_number=1
    )
    return inquiry, tools


@pytest.mark.asyncio
class TestTheInvestigatorExploresAndReports:
    async def test_a_look_runs_and_its_figure_may_be_quoted(self, monkeypatch):
        inquiry, tools = await _run(monkeypatch, [_difference_look(), _report(_hypothesis())])

        assert inquiry.reported
        (lead,) = inquiry.leads
        assert lead.nature is ci.Nature.UNEXPLAINED_DIFFERENCE
        assert lead.evidence == (("L1", "The difference is 18,598,268.39."),)
        # What is at stake is the figure the look returned, never the model's.
        assert lead.at_stake == Decimal("18598268.39")
        assert lead.at_stake_from == "L1"
        # Prose is not a document kind, and is dropped.
        assert lead.documents == (DocumentKind.SALES_REGISTER, DocumentKind.SALES_INVOICE)
        assert [look.ref for look in inquiry.looks] == ["L1"]
        assert tools.calls[0].tool == "check_arithmetic" and tools.calls[0].ok

    async def test_the_brief_and_the_looks_on_offer_are_what_it_starts_from(self, monkeypatch):
        seen: list = []
        await _run(monkeypatch, [_report()], seen)
        (_, first), *_ = seen
        assert BRIEF in first[-1]
        assert '"bank_pattern"' in first[-1]
        assert '"run_probe"' not in first[-1]

    async def test_what_came_back_is_put_back_numbered(self, monkeypatch):
        seen: list = []
        await _run(monkeypatch, [_difference_look(), _report()], seen)
        second = seen[1][1]
        assert "L1 check_arithmetic" in second[-1]
        assert "18598268.39" in second[-1]
        # Its own request is put back too, so it can see what it asked.
        assert "check_arithmetic" in second[-2]

    async def test_a_figure_nobody_computed_is_sent_back_once_by_name(self, monkeypatch):
        invented = _hypothesis(
            statement="Receipts exceed declared sales by 18.6 million, about 775% of what was declared."
        )
        seen: list = []
        inquiry, _ = await _run(
            monkeypatch, [_difference_look(), _report(invented), _report(_hypothesis())], seen
        )

        correction = seen[2][1][-1]
        assert "not accepted" in correction
        assert "775" in correction
        assert [lead.title for lead in inquiry.leads] == ["Receipts from customers exceed declared sales"]

    async def test_a_figure_still_invented_after_that_is_withheld_and_counted(self, monkeypatch):
        invented = _hypothesis(title="A pattern", statement="Receipts are 875.29% of declared sales.")
        sound = _hypothesis()
        inquiry, _ = await _run(
            monkeypatch, [_difference_look(), _report(invented, sound), _report(invented, sound)]
        )

        assert [lead.title for lead in inquiry.leads] == [sound["title"]]
        assert inquiry.withheld == 1
        assert "A pattern" in inquiry.withheld_because

    async def test_a_look_that_would_write_is_refused_and_writes_nothing(self, monkeypatch):
        probe = {
            "looks": [
                {"tool": "run_probe", "arguments": {"key": "x", "spec": {}}, "why": "To file a probe."},
            ]
        }
        inquiry, tools = await _run(monkeypatch, [probe, _report()])

        (look,) = inquiry.looks
        assert not look.ok
        assert "not a look available here" in (look.call.error or "")
        # Recorded, so the run shows what was asked and refused.
        assert tools.calls == [look.call]

    async def test_no_exploring_tool_writes(self):
        offered = {tool.name: tool for tool in tools_for(Capability.INVESTIGATOR)}
        assert set(ci.EXPLORING) <= set(offered)
        assert not any(offered[name].mutates for name in ci.EXPLORING)

    async def test_evidence_must_point_at_a_look_that_ran(self, monkeypatch):
        cited = _hypothesis(
            evidence=[
                {"look": "L1", "shows": "The difference is 18,598,268.39."},
                {"look": "L7", "shows": "Something nobody looked at."},
                {"look": "BRIEF", "shows": "Declared sales are 2,398,931.61."},
            ]
        )
        inquiry, _ = await _run(monkeypatch, [_difference_look(), _report(cited)])
        assert [ref for ref, _ in inquiry.leads[0].evidence] == ["L1", "BRIEF"]

    async def test_a_figure_at_stake_the_look_did_not_return_is_not_taken(self, monkeypatch):
        wrong = _hypothesis(at_stake={"look": "L1", "figure": "18600000.00"})
        inquiry, _ = await _run(monkeypatch, [_difference_look(), _report(wrong)])
        assert inquiry.leads[0].at_stake is None

    async def test_a_request_carries_a_priority_and_a_reason_and_no_confidence(self, monkeypatch):
        inquiry, _ = await _run(monkeypatch, [_report()])
        document, question = inquiry.asks
        assert document.kind == "DOCUMENT" and document.document is DocumentKind.SALES_REGISTER
        assert document.priority == "HIGH"
        assert "confidence" not in document.as_dict()
        # A document ask that names no document cannot be matched to anything
        # that arrives, so it is a question.
        assert question.kind == "INFORMATION" and question.document is None
        assert question.priority == "MEDIUM"

    async def test_looking_is_bounded(self, monkeypatch):
        """A model that never stops asking is told when the looks are spent, and
        a model that still does not report is recorded as not reporting."""
        endless = {
            "looks": [
                {"tool": "check_arithmetic", "arguments": {"expression": f"{n} + 1"}, "why": "again"}
                for n in range(ci.PER_REPLY + 3)
            ]
        }
        seen: list = []
        inquiry, _ = await _run(monkeypatch, [endless] * (ci.MAX_REPLIES + 2), seen)

        assert not inquiry.reported
        assert "did not report" in inquiry.declined
        ran = [look for look in inquiry.looks if look.ok]
        assert len(ran) == ci.BUDGET
        assert inquiry.replies == ci.MAX_REPLIES
        assert any("No looks remain" in messages[-1] for _, messages in seen)

    async def test_no_model_is_said_rather_than_read_as_nothing_found(self, monkeypatch):
        inquiry, _ = await _run(monkeypatch, [{"stand_in": True}])
        assert inquiry.stand_in
        assert not inquiry.reported

    async def test_a_reply_it_cannot_read_twice_is_recorded_as_such(self, monkeypatch):
        scripted(monkeypatch, [])

        async def prose(self, *, role, messages, context=None, **kwargs):
            return CompletionResult(text="I think the account is a conduit.", model="scripted")

        monkeypatch.setattr(llm_service.LLMService, "complete", prose)
        inquiry = await ci.investigate(
            LLMService(),
            ToolContext(session=None, case_id=None),
            context=_context(),
            brief=BRIEF,
            case_ref="VAT-2026-00077",
            round_number=1,
        )
        assert not inquiry.reported
        assert inquiry.replies == 2
        assert "could not be read" in inquiry.declined

    async def test_nothing_found_is_a_real_answer(self, monkeypatch):
        inquiry, _ = await _run(monkeypatch, [_report()])
        assert inquiry.reported
        assert inquiry.leads == []


# ---------------------------------------------------------------- on a case
async def _a_case(session):
    """A bank statement that stops short of the period, and a return."""
    from app.investigation.enums import DatasetKind, ParseStatus, RoundStatus, RoundTrigger
    from app.investigation.models import BankLine, Dataset, InvestigationRound, VatReturnBox
    from app.models import AuditCase, CaseDocument, Taxpayer

    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3009990001",
        vat_number="300999000100003",
        contact_phone="+966500000077",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2024-{uuid.uuid4().int % 100000:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="Investigator test",
        tax_period_from=date(2024, 1, 1),
        tax_period_to=date(2024, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()

    def document(kind):
        return CaseDocument(
            case_id=case.id,
            document_kind=kind,
            filename=f"{kind.value.lower()}.xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            size_bytes=10,
            sha256=uuid.uuid4().hex,
            data=b"not read here",
        )

    statement_file, return_file = document(DocumentKind.BANK_STATEMENT), document(DocumentKind.VAT_RETURN)
    session.add_all([statement_file, return_file])
    await session.flush()
    statement = Dataset(
        case_id=case.id,
        document_id=statement_file.id,
        kind=DatasetKind.BANK_STATEMENT,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        opening_balance=Decimal("500.00"),
        statement_holder="Example Trading Co",
    )
    vat_return = Dataset(
        case_id=case.id,
        document_id=return_file.id,
        kind=DatasetKind.VAT_RETURN,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        period_from=date(2024, 1, 1),
        period_to=date(2024, 3, 31),
    )
    session.add_all([statement, vat_return])
    await session.flush()
    for line in _statement():
        session.add(
            BankLine(
                dataset_id=statement.id,
                row_number=line.row,
                transaction_date=line.when,
                description=line.narrative,
                deposit_amount=line.money_in or None,
                withdrawal_amount=line.money_out or None,
                running_balance=line.balance,
            )
        )
    session.add(
        VatReturnBox(
            dataset_id=vat_return.id,
            box_code="1",
            box_key="standard_rated_sales",
            label="Standard rated sales",
            section="SALES",
            amount=Decimal("60000.00"),
            vat=Decimal("9000.00"),
        )
    )
    round_ = InvestigationRound(
        case_id=case.id,
        round_number=1,
        trigger=RoundTrigger.INITIAL,
        status=RoundStatus.COMPLETED,
    )
    session.add(round_)
    await session.commit()
    return case, round_


def _explored() -> list[dict]:
    return [
        {
            "looks": [
                {"tool": "bank_movements", "arguments": {"direction": "in", "top": 3}, "why": "Who pays in."},
                {"tool": "bank_pattern", "arguments": {}, "why": "Does the money stay?"},
            ]
        },
        {
            "report": {
                "summary": "Nearly everything paid in is paid out again the same day.",
                "hypotheses": [
                    {
                        "title": "Money passes through the account",
                        "nature": "PATTERN",
                        "statement": (
                            "TRANSFER FROM NORTHWIND ACCT 900001 paid in 10,045,000.00, 99.26% of money in, "
                            "and the same amounts left on the same days."
                        ),
                        "evidence": [
                            {"look": "L1", "shows": "One narrative carries 99.26% of money in."},
                            {"look": "L2", "shows": "10 pairs of equal and opposite amounts, 10,045,000.00."},
                        ],
                        "alternatives": ["The taxpayer settles a related party's suppliers on its behalf."],
                        "would_settle_it": "Who holds account 900001, and the contracts with both parties.",
                        "documents": ["CONTRACT", "BANK_STATEMENT"],
                        "at_stake": {"look": "L1", "figure": "10045000.00"},
                    }
                ],
                "context": [
                    {
                        "fact": "Almost nothing paid in stays in the account.",
                        "evidence": [{"look": "L2", "shows": "Retained over the period: 75000.00."}],
                        "raises": None,
                    }
                ],
                "requests": [
                    {
                        "ask": "Who holds account 900001.",
                        "kind": "INFORMATION",
                        "document": None,
                        "why": "Settles whether the money is the taxpayer's own.",
                        "priority": "HIGH",
                    }
                ],
            }
        },
    ]


@pytest.mark.asyncio
class TestOnACase:
    async def test_it_opens_questions_from_what_it_found(self, clean_tables, monkeypatch):
        from sqlalchemy import select

        from app.ai import context as case_context
        from app.db import SessionLocal
        from app.investigation import case_investigation
        from app.investigation.enums import SignalOrigin
        from app.investigation.models import AgentRun

        seen: list = []
        scripted(monkeypatch, _explored(), seen)
        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            snapshot = await case_context.build(session, case.id, round_number=1)
            outcome = await case_investigation.run(
                session, case_id=case.id, round_=round_, context=snapshot, raised=[], llm=LLMService()
            )
            await session.commit()

            (signal,) = outcome.signals
            assert outcome.reported
            assert signal.origin is SignalOrigin.CASE_INVESTIGATION
            assert signal.amount == Decimal("10045000.00")
            assert DocumentKind.CONTRACT in signal.needs
            assert signal.detail["nature"] == "AI-identified hypothesis"
            assert [look["ref"] for look in signal.detail["investigated"]["looks"]] == ["L1", "L2"]
            assert not signal.measured

            run = (await session.execute(select(AgentRun).where(AgentRun.case_id == case.id))).scalar_one()
            assert run.report["kind"] == ci.AGENT
            assert run.report["requests"][0]["priority"] == "HIGH"
            assert [call["tool"] for call in run.tool_calls] == ["bank_movements", "bank_pattern"]
            assert run.tool_calls[1]["result"]["retained"] == "75000.00"

        brief = seen[0][1][-1]
        # The statement's own dates beside the case period, counted in days.
        assert "it stops" in brief and "before the period ends" in brief
        assert "opening balance 500.00" in brief

    async def test_the_panel_shows_what_it_found_and_what_it_proposes_asking(self, client, monkeypatch):
        from app.ai import context as case_context
        from app.db import SessionLocal
        from app.investigation import case_investigation, coordinator
        from app.investigation.models import InvestigationRound

        scripted(monkeypatch, _explored())
        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            snapshot = await case_context.build(session, case.id, round_number=1)
            outcome = await case_investigation.run(
                session, case_id=case.id, round_=round_, context=snapshot, raised=[], llm=LLMService()
            )
            round_ = await session.get(InvestigationRound, round_.id)
            await coordinator.open_from_signals(
                session, case_id=case.id, round_=round_, signals=outcome.signals
            )
            await session.commit()

        response = await client.get(f"/api/cases/{case.id}/investigation/hypotheses")
        assert response.status_code == 200, response.text
        body = response.json()
        (question,) = body["hypotheses"]
        assert question["origin"] == "CASE_INVESTIGATION"
        assert question["state"] == "PROPOSED"
        assert question["investigated"]["nature_label"] == "AI-identified hypothesis"
        assert question["investigated"]["alternatives"]
        assert "investigated" not in question["detail"]
        report = body["investigator"]
        assert report["summary"].startswith("Nearly everything")
        assert report["requests"][0]["ask"] == "Who holds account 900001."
        assert report["looks"] == 2

    async def test_a_case_with_nothing_read_is_not_investigated(self, clean_tables, monkeypatch):
        from app.ai import context as case_context
        from app.db import SessionLocal
        from app.investigation import case_investigation
        from app.investigation.enums import RoundStatus, RoundTrigger
        from app.investigation.models import InvestigationRound
        from app.models import AuditCase, Taxpayer

        seen: list = []
        scripted(monkeypatch, _explored(), seen)
        async with SessionLocal() as session:
            taxpayer = Taxpayer(
                name="Empty Co",
                tin="3009990002",
                vat_number="300999000200003",
                contact_phone="+966500000078",
                contact_address="Riyadh",
                email="empty@example.test",
            )
            session.add(taxpayer)
            await session.flush()
            case = AuditCase(
                case_number="VAT-2024-00999",
                taxpayer_id=taxpayer.id,
                creation_reason="x",
                tax_period_from=date(2024, 1, 1),
                tax_period_to=date(2024, 3, 31),
                audit_manager="M",
                audit_supervisor="S",
                audit_officer="O",
            )
            session.add(case)
            await session.flush()
            round_ = InvestigationRound(
                case_id=case.id, round_number=1, trigger=RoundTrigger.INITIAL, status=RoundStatus.COMPLETED
            )
            session.add(round_)
            await session.commit()
            snapshot = await case_context.build(session, case.id, round_number=1)
            outcome = await case_investigation.run(
                session, case_id=case.id, round_=round_, context=snapshot, raised=[], llm=LLMService()
            )
        assert outcome.signals == []
        assert not [agent for agent, _ in seen if agent == ci.AGENT]


# ------------------------------------------------- a test the questions can run
class TestAPassThroughCanBePutToATest:
    """What the investigator proposes has to be testable by a probe committed to
    a direction before it runs, or every question it opens ends unresolved.
    Two shapes make a bank-flow explanation testable, and both count with the
    same arithmetic the investigator's own look used."""

    def _ctx(self):
        from app.investigation.enums import DatasetKind
        from tests.spec_fixtures import bank, bank_line, context

        lines = [
            bank_line(
                row_number=line.row,
                transaction_date=line.when,
                description=line.narrative,
                deposit_amount=line.money_in or None,
                withdrawal_amount=line.money_out or None,
                running_balance=line.balance,
            )
            for line in _statement()
        ]
        return context(**{DatasetKind.BANK_STATEMENT: bank(lines)})

    def _probe(self, shape: str, op: str, value: str, **extra):
        from app.probes.spec import Probe

        return Probe.from_json(
            {
                "key": f"flow-{shape.lower()}",
                "dataset": "BANK_STATEMENT",
                "shape": shape,
                "threshold": {"op": op, "value": value},
                **extra,
            }
        )

    def test_what_stays_is_measured_and_judged(self):
        from app.probes import engine
        from app.probes.spec import ProbeStatus

        result = engine.execute(self._probe("RETENTION", "lt", "0.01"), self._ctx())
        assert result.status is ProbeStatus.FLAGGED
        assert result.measured == Decimal("0.0074")
        assert result.metrics["retained"] == "75000.00"
        assert "still in the account" in result.summary

    def test_money_leaving_on_the_day_it_came_is_measured_the_same_way_as_the_look(self):
        from app.probes import engine
        from app.probes.spec import ProbeStatus

        result = engine.execute(self._probe("MATCHED_DAYS", "gt", "0.5"), self._ctx())
        look = bank_tools.pattern(_statement())
        assert result.status is ProbeStatus.FLAGGED
        assert result.metrics["matched_days"] == str(look["days_in_matched_by_out"])
        assert result.metrics["value_in_on_matched_days"] == look["value_in_on_matched_days"]

    def test_a_date_window_narrows_both(self):
        from app.probes import engine

        result = engine.execute(
            self._probe(
                "RETENTION",
                "lt",
                "0.01",
                where=[{"field": "transaction_date", "op": "gte", "value": "2024-02-09"}],
            ),
            self._ctx(),
        )
        # Only the customers' receipts fall after the pass-through stopped.
        assert result.measured == Decimal("1.0000")

    def test_they_read_a_bank_statement_and_nothing_else(self):
        from app.probes.spec import Probe, SpecError

        with pytest.raises(SpecError):
            Probe.from_json({"key": "x", "dataset": "SALES_REGISTER", "shape": "RETENTION"})
        with pytest.raises(SpecError):
            Probe.from_json(
                {
                    "key": "x",
                    "dataset": "BANK_STATEMENT",
                    "shape": "MATCHED_DAYS",
                    "measure": "deposit_amount",
                }
            )

    def test_the_language_a_model_is_given_names_them(self):
        from app.probes.spec import spec_language

        language = spec_language()
        assert "RETENTION" in language and "MATCHED_DAYS" in language


# ------------------------------------------------- a period nothing is about
class TestAPeriodNoDocumentIsAbout:
    """A case opened with the wrong dates made every period check wrong at once:
    the statement read as hundreds of days short, every line as mis-dated, and a
    question opened about the "audit week" the documents never mention. The
    checks now say that the case period and the documents do not meet, naming
    both, rather than judging one against the other."""

    def _statement(self, start: date, days: int):
        from tests.spec_fixtures import bank_line

        return [
            bank_line(
                row_number=n, transaction_date=start + timedelta(days=n), deposit_amount=Decimal("100.00")
            )
            for n in range(days)
        ]

    def test_a_statement_that_never_meets_the_period_says_both(self):
        from app.investigation.enums import RuleStatus
        from app.rules.registry import get_rule
        from tests.spec_fixtures import case

        ctx = case(
            statement=self._statement(date(2024, 1, 1), 80), period=(date(2026, 10, 1), date(2026, 10, 7))
        )
        outcome = get_rule("BNK-PER-001").evaluate(ctx)
        assert outcome.status is RuleStatus.EXCEPTION
        assert "2024-01-01" in outcome.summary and "2026-10-01" in outcome.summary
        assert "days short" not in outcome.summary

    def test_a_statement_some_days_short_is_still_reported_as_short(self):
        from app.investigation.enums import RuleStatus
        from app.rules.registry import get_rule
        from tests.spec_fixtures import case

        ctx = case(statement=self._statement(date(2025, 1, 1), 80))
        outcome = get_rule("BNK-PER-001").evaluate(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert "short" in outcome.summary

    def test_dates_are_not_judged_against_a_period_nothing_falls_in(self):
        import app.rules.spec_rules  # noqa: F401 - registers every implementation
        from app.investigation.enums import RuleStatus
        from tests.spec_fixtures import case, outcome_of

        ctx = case(
            statement=self._statement(date(2022, 1, 1), 80), period=(date(2026, 10, 1), date(2026, 10, 7))
        )
        outcome = outcome_of(ctx, "DATA-011")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "None of the documents falls inside" in (outcome.skipped_reason or "")

    def test_one_document_inside_the_period_makes_it_a_real_period(self):
        from app.rules import period
        from tests.spec_fixtures import case

        assert period.outside(case(statement=self._statement(date(2025, 3, 1), 10))) == ""
        assert period.outside(case(statement=self._statement(date(2022, 1, 1), 10)))

    def _purchases(self, *dates: date):
        from tests.spec_fixtures import row

        return [
            row(f"PI-{n}", invoice_date=when, amount_excl_vat=Decimal("1000"), vat_charged=Decimal("150"))
            for n, when in enumerate(dates)
        ]

    def _out_of_period(self, ctx):
        import app.rules.recon_bridges  # noqa: F401 - registers the builders
        from app.investigation.enums import ReconciliationKind
        from app.rules.recon_runner import run

        return next(r for r in run(ctx) if r.kind is ReconciliationKind.OUT_OF_PERIOD_PURCHASES)

    def test_the_purchases_dated_outside_card_declines_with_it(self):
        """It put every line's tax on the screen as a figure nothing explained:
        all of the register, against a week no document is about."""
        from app.investigation.enums import ReconciliationStatus
        from app.rules.recon_catalogue import Blocker
        from tests.spec_fixtures import case, vat_return

        ctx = case(
            purchases=self._purchases(date(2025, 4, 10), date(2025, 5, 22)),
            returned=vat_return(period=(date(2025, 4, 1), date(2025, 6, 30))),
            period=(date(2026, 10, 1), date(2026, 10, 9)),
        )
        found = self._out_of_period(ctx)
        assert found.status is ReconciliationStatus.NOT_RUN
        assert found.blocked.blocker is Blocker.MAPPING, "the case period is the auditor's to settle"
        assert "None of the documents falls inside" in found.blocked.says
        assert found.bridge.declared is None

    def test_and_still_measures_them_against_a_period_the_documents_meet(self):
        from tests.spec_fixtures import case, vat_return

        ctx = case(
            purchases=self._purchases(date(2025, 3, 20), date(2025, 4, 10)),
            returned=vat_return(period=(date(2025, 4, 1), date(2025, 6, 30))),
            period=(date(2025, 4, 1), date(2025, 6, 30)),
        )
        found = self._out_of_period(ctx)
        assert found.bridge.declared == Decimal("150.00")
        assert "1 of 2 line(s)" in found.bridge.declared_source


# ---------------------------------------------- rule 22 says only what stands
class TestRuleTwentyTwoSaysOnlyWhatIsEstablished:
    """A statement whose credit side is mostly a claimed transfer nobody has
    established. Stored as *the* difference, the end of the band that counts
    that claim as customer receipts read as hundreds of millions undeclared -
    a conclusion about money whose nature is the open question. The established
    end is stored; the band and the unplaced value travel beside it."""

    CUSTOMER = "Payment for goods, invoice 2210"
    CLAIMED = "تحويل داخلي من ABC رقم حساب المرسل 800008"
    SALES, OUTPUT_VAT = Decimal("2200000.00"), Decimal("330000.00")
    TRANSFER = Decimal("368543500.00")

    def _readings(self, confirmed: bool):
        from app.ai.criteria import Label
        from app.investigation.questions import INTERNAL_TRANSFER
        from app.investigation.receipts import Reading, fingerprint

        return {
            fingerprint(self.CUSTOMER): Reading(
                wording=self.CUSTOMER,
                key=fingerprint(self.CUSTOMER),
                label=Label.ENGAGES,
                reason="names an invoice",
                confirmed=confirmed,
            ),
            fingerprint(self.CLAIMED): Reading(
                wording=self.CLAIMED,
                key=fingerprint(self.CLAIMED),
                label=Label.EXCLUDED,
                reason="says internal transfer",
                account_reference="800008",
                disqualifier=INTERNAL_TRANSFER,
                counterparty_name="ABC",
                confirmed=confirmed,
            ),
        }

    def _run(self, received: Decimal, *, confirmed: bool = True):
        from app.investigation.enums import ReconciliationKind
        from app.investigation.questions import RECEIPT_QUESTION_KEY
        from app.rules.recon_runner import run
        from tests.spec_fixtures import bank, bank_line, case, vat_return

        lines = [
            bank_line(
                row_number=2,
                transaction_date=date(2025, 1, 5),
                description=self.CUSTOMER,
                deposit_amount=received,
            ),
            bank_line(
                row_number=3,
                transaction_date=date(2025, 1, 6),
                description=self.CLAIMED,
                deposit_amount=self.TRANSFER,
            ),
        ]
        readings = self._readings(confirmed)
        ctx = case(
            returned=vat_return(
                amounts={"standard_rated_sales": self.SALES}, vats={"standard_rated_sales": self.OUTPUT_VAT}
            ),
            statement=bank(lines),
            readings={RECEIPT_QUESTION_KEY: readings if confirmed else {}},
        )
        ctx.proposed_readings = {RECEIPT_QUESTION_KEY: readings}
        return next(r for r in run(ctx) if r.kind is ReconciliationKind.BANK_RECEIPTS_VS_RETURN)

    def test_the_established_difference_is_stored_and_the_band_beside_it(self):
        from app.investigation.enums import ReconciliationStatus
        from app.investigation.reconciliation import _settled

        found = self._run(Decimal("3000000.00"))
        assert found.status is ReconciliationStatus.UNEXPLAINED
        residual, position = _settled(found.bridge)
        # The customer receipts against what was declared, and nothing else.
        assert residual == Decimal("-470000.00")
        assert position["band"]["unplaced"] == "368543500.00"
        assert position["band"]["widest"] == "-369013500.00"
        assert position["receipts"]["comparable"] == "3000000.00"
        assert position["receipts"]["unplaced_lines"] == "1"

    def test_a_band_across_nothing_stores_no_difference(self):
        """One end says receipts exceed declared sales, the other the reverse.
        Neither is the difference, and a figure in red would claim one."""
        from app.investigation.enums import ReconciliationStatus
        from app.investigation.reconciliation import _settled

        found = self._run(Decimal("2000000.00"))
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        residual, position = _settled(found.bridge)
        assert residual is None
        assert position["band"]["established"] == ""

    def test_readings_nobody_agreed_are_said_beside_the_refusal_never_in_it(self):
        from app.investigation.enums import ReconciliationStatus

        found = self._run(Decimal("3000000.00"), confirmed=False)
        # Nothing agreed: every credit unplaced, so the comparison is held.
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.bridge.position["receipts"]["comparable"] == "0.00"
        proposed = found.bridge.position["as_proposed"]
        assert proposed["comparable"] == "3000000.00"
        assert proposed["comparable_less_declared"] == "470000.00"
        assert proposed["unplaced"] == "368543500.00"
        assert proposed["wordings_not_confirmed"] == "2"

    def test_agreed_readings_carry_no_proposal_figures(self):
        found = self._run(Decimal("3000000.00"))
        assert "as_proposed" not in found.bridge.position

    def test_the_sentence_names_the_established_difference_and_what_widens_it(self):
        from types import SimpleNamespace

        from app.ai.context import _reconciliation_sentence
        from app.investigation.enums import ReconciliationStatus

        record = SimpleNamespace(
            label="Customer receipts against declared sales including VAT",
            declared=Decimal("2530000.00"),
            reconstructed=Decimal("371543500.00"),
            unexplained=Decimal("-470000.00"),
            explained=Decimal("0.00"),
            status=ReconciliationStatus.UNEXPLAINED,
            position={
                "band": {"established": "-470000.00", "widest": "-369013500.00", "unplaced": "368543500.00"}
            },
        )
        sentence = _reconciliation_sentence(record)
        assert "-470000.00" in sentence and "368543500.00" in sentence
        assert "cannot be placed" in sentence


class TestOnePlacementForTheComparisonAndTheScreen:
    """The Readings tab said "out of the comparison" above a sentence saying the
    credit was not excluded, while the comparison put it on neither side."""

    def _read(self, label, **kwargs):
        from app.investigation.receipts import Reading

        return Reading(wording="w", key="k", label=label, reason="", confirmed=True, **kwargs)

    def test_a_transfer_from_an_account_nobody_established_is_unplaced(self):
        from app.ai.criteria import Label
        from app.investigation.questions import INTERNAL_TRANSFER
        from app.rules.recon_bridges import UNPLACED, placement

        read = self._read(Label.EXCLUDED, account_reference="800008", disqualifier=INTERNAL_TRANSFER)
        assert placement(read, frozenset(), frozenset()) == UNPLACED

    def test_the_same_transfer_from_an_established_account_is_excluded(self):
        from app.ai.criteria import Label
        from app.investigation.bank_accounts import normalise
        from app.investigation.questions import INTERNAL_TRANSFER
        from app.rules.recon_bridges import EXCLUDED, placement

        read = self._read(Label.EXCLUDED, account_reference="800008", disqualifier=INTERNAL_TRANSFER)
        assert placement(read, frozenset({normalise("800008")}), frozenset()) == EXCLUDED

    def test_payment_for_a_supply_is_comparable_and_an_unread_line_is_not(self):
        from app.ai.criteria import Label
        from app.rules.recon_bridges import COMPARABLE, UNPLACED, placement

        assert placement(self._read(Label.ENGAGES), frozenset(), frozenset()) == COMPARABLE
        assert placement(None, frozenset(), frozenset()) == UNPLACED

    def test_a_bank_period_short_of_the_case_is_an_evidence_issue(self):
        from app.investigation.flags import FLAG_DEFINITIONS

        (found,) = [flag for flag in FLAG_DEFINITIONS if "BNK-PER-001" in flag.contributing_rules]
        assert found.title.startswith("Evidence completeness")
        assert not found.vat_impact_calculable


# --------------------------------------------- one gap, one question, measured
GAP = Decimal("18238428.65")


def _reasoned(amount: Decimal = GAP):
    from app.investigation.enums import SignalOrigin
    from app.investigation.signals import Signal

    return Signal(
        origin=SignalOrigin.CASE_INVESTIGATION,
        key="investigation-receipts-exceed",
        statement="Receipts from customers exceed declared sales.",
        amount=amount,
        detail={
            "why": "Receipts from four customers exceed declared sales.",
            "investigated": {
                "title": "Receipts from customers exceed declared sales",
                "alternatives": ["Advances"],
            },
        },
    )


def _measured(amount: Decimal = -GAP):
    from app.investigation.enums import SignalOrigin
    from app.investigation.signals import Signal

    return Signal(
        origin=SignalOrigin.RECONCILIATION_DIFFERENCE,
        key="recon:BANK_RECEIPTS_VS_RETURN",
        statement="Customer receipts against the sales the return declares: the difference that stands is "
        f"{amount}.",
        refs=("recon:BANK_RECEIPTS_VS_RETURN@r2",),
        amount=amount,
        detail={"unexplained": str(amount)},
    )


def _stored(case, round_, signal):
    """A question as a case opened before the two were folded holds it."""
    from app.investigation.enums import HypothesisState
    from app.investigation.models import Hypothesis

    return Hypothesis(
        case_id=case.id,
        round_id=round_.id,
        opened_round=1,
        origin=signal.origin,
        signal_key=signal.key,
        signal_statement=signal.statement,
        signal_refs=list(signal.refs),
        signal_detail=dict(signal.detail),
        amount_at_stake=signal.amount,
        state=HypothesisState.PROPOSED,
    )


@pytest.mark.asyncio
class TestOneGapIsOneQuestion:
    """The investigator put 18,238,428.65 at stake in a round where rule 22
    could not conclude; agreed readings let it conclude on exactly that figure
    the next round, and the two arrived as two questions about one gap. A
    measured signal stating the figure an investigator's question put at stake
    is that question, measured."""

    async def _open(self, session, round_, *signals):
        from app.investigation import coordinator

        return await coordinator.open_from_signals(
            session, case_id=round_.case_id, round_=round_, signals=list(signals)
        )

    async def _questions(self, session, case_id):
        from sqlalchemy import select

        from app.investigation.models import Hypothesis

        return (
            (await session.execute(select(Hypothesis).where(Hypothesis.case_id == case_id))).scalars().all()
        )

    async def test_the_comparison_lands_on_the_investigators_question(self, clean_tables):
        from app.db import SessionLocal
        from app.investigation.enums import HypothesisState, SignalOrigin

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            await self._open(session, round_, _reasoned())
            opened = await self._open(session, round_, _measured())

            assert opened == []
            (question,) = await self._questions(session, case.id)
            assert question.signal_key == "recon:BANK_RECEIPTS_VS_RETURN"
            assert question.origin is SignalOrigin.RECONCILIATION_DIFFERENCE
            assert question.signal_statement.startswith("Customer receipts")
            assert question.amount_at_stake == -GAP
            assert question.state is HypothesisState.PROPOSED
            # The investigator's reasoning stays on it, and where it began.
            assert question.signal_detail["investigated"]["alternatives"] == ["Advances"]
            assert question.signal_detail["first_raised_by"] == "the investigator, in round 1"
            assert question.signal_detail["unexplained"] == str(-GAP)

    async def test_a_later_round_keeps_the_reasoning(self, clean_tables):
        from app.db import SessionLocal

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            await self._open(session, round_, _reasoned())
            await self._open(session, round_, _measured())
            # The comparison raised again, as every round raises it: from the
            # documents, knowing nothing of the investigator.
            await self._open(session, round_, _measured())

            (question,) = await self._questions(session, case.id)
            assert "investigated" in question.signal_detail
            assert "first_raised_by" in question.signal_detail

    async def test_the_investigator_raising_it_again_does_not_unmeasure_it(self, clean_tables):
        from app.db import SessionLocal
        from app.investigation.enums import SignalOrigin

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            await self._open(session, round_, _reasoned())
            await self._open(session, round_, _measured())
            await self._open(session, round_, _reasoned())

            questions = await self._questions(session, case.id)
            assert len(questions) == 1
            assert questions[0].origin is SignalOrigin.RECONCILIATION_DIFFERENCE
            assert questions[0].signal_statement.startswith("Customer receipts")

    async def test_another_figure_is_another_question(self, clean_tables):
        from app.db import SessionLocal

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            await self._open(session, round_, _reasoned())
            await self._open(session, round_, _measured(Decimal("-5000000.00")))
            assert len(await self._questions(session, case.id)) == 2

    async def test_small_figures_agreeing_are_not_one_question(self, clean_tables):
        from app.db import SessionLocal

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            await self._open(session, round_, _reasoned(Decimal("40.00")))
            await self._open(session, round_, _measured(Decimal("-40.00")))
            assert len(await self._questions(session, case.id)) == 2

    async def test_a_question_the_auditor_settled_stays_settled(self, clean_tables):
        from app.db import SessionLocal
        from app.investigation.enums import HypothesisState

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            (question,) = await self._open(session, round_, _reasoned())
            question.state = HypothesisState.DISMISSED
            await session.flush()
            await self._open(session, round_, _measured())

            (question,) = await self._questions(session, case.id)
            assert question.state is HypothesisState.DISMISSED
            assert question.signal_key == "recon:BANK_RECEIPTS_VS_RETURN"

    async def test_in_one_round_the_reasoning_joins_the_measured_question(self):
        """Raised in the same round as the comparison, the investigator's
        question is not opened at all; what it found travels on the signal."""
        from app.investigation import case_investigation

        measured = _measured()
        inquiry = ci.Inquiry(
            leads=[
                ci.Lead(
                    key="investigation-x",
                    title="Receipts from customers exceed declared sales",
                    nature=ci.Nature.UNEXPLAINED_DIFFERENCE,
                    statement="Receipts exceed declared sales.",
                    evidence=(),
                    alternatives=("Advances",),
                    would_settle_it="The sales register.",
                    documents=(),
                    at_stake=GAP,
                    at_stake_from="L7",
                )
            ]
        )
        assert case_investigation.to_signals(inquiry, raised=[measured]) == []
        assert measured.detail["investigated"]["alternatives"] == ["Advances"]

    async def test_a_case_already_holding_both_works_only_the_measured_one(self, clean_tables):
        """The folded question is not worked either: that would be the same
        gap tested twice, at the price of one of them."""
        from app.db import SessionLocal
        from app.investigation import coordinator
        from app.investigation.enums import SignalOrigin

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            for signal in (_reasoned(), _measured()):
                session.add(_stored(case, round_, signal))
            await session.flush()

            queue = await coordinator._worth_working(session, case.id, limit=6)
            assert [record.origin for record in queue] == [SignalOrigin.RECONCILIATION_DIFFERENCE]

    async def test_a_case_already_holding_both_shows_one_and_keeps_the_reasoning(self, client):
        """Opened before the two were folded where they are raised: the panel
        shows the measured question, with the investigator's reasoning on it."""
        from app.db import SessionLocal
        from app.investigation.enums import SignalOrigin

        async with SessionLocal() as session:
            case, round_ = await _a_case(session)
            for signal in (_reasoned(), _measured()):
                session.add(_stored(case, round_, signal))
            await session.commit()

        body = (await client.get(f"/api/cases/{case.id}/investigation/hypotheses")).json()
        (question,) = body["hypotheses"]
        assert question["origin"] == SignalOrigin.RECONCILIATION_DIFFERENCE.value
        assert question["investigated"]["alternatives"] == ["Advances"]
