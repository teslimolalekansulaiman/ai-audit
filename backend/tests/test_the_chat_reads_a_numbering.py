"""Asked whether the invoices run in sequence, the chat answers from the engine.

Reported from the panel. An auditor asked whether the purchase invoices were in
sequence and was told the purchase check "was not run on this case ... meaning
the engine did not attempt" it - when it had declined for a reason it had
written down and the chat was never shown. Asked the same of the sales register,
the chat drafted an answer and showed nothing: it had named the register's
series itself, 2502 and 2503, off a sample, and the guard withheld the whole
reply for quoting figures nobody measured. The guard was right. What was wrong
was that nothing the chat could reach would read a numbering for it:

* the round's sequence check grouped on letters alone and had declined on a
  numbering written in digits;
* the validation check that does read one sat on a screen the conversation could
  not see;
* the rule a tool did return came back as a bare NOT_RUN, its reason left out.

And one thing the guard had wrong: an invoice quoted whole - 2025-11-000168, as
the purchase register holds it - was read digit by digit as the figure 000168.

All synthetic.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.ai import chat
from app.ai.context import CaseContext, CaseFacts, DocumentFacts
from app.ai.guards import check_numbers
from app.ai.tools import Capability, ToolContext, invoke, tools_for
from app.domain.documents import DocumentKind
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    RoundStatus,
    RoundTrigger,
    RuleCategory,
    RuleStatus,
    Severity,
)
from app.investigation.models import Dataset, InvestigationRound, RegisterRow, RuleResult
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ToolRequest
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult
from app.models import AuditCase, CaseDocument, Taxpayer

pytestmark = pytest.mark.asyncio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Year 25, series 02: the domestic numbering, with 250200400 never issued.
DOMESTIC = [250200374 + n for n in range(40) if 250200374 + n != 250200400]
#: Year 25, series 03: exports, written in the same digits.
EXPORTS = [250300028 + n for n in range(5)]


@pytest.fixture
async def case(session) -> AuditCase:
    taxpayer = Taxpayer(
        name="Example Plastics Co",
        tin="3009876543",
        vat_number="300987654300003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    record = AuditCase(
        case_number="VAT-2026-09611",
        taxpayer_id=taxpayer.id,
        creation_reason="Risk selection",
        tax_period_from=date(2025, 10, 1),
        tax_period_to=date(2025, 12, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


async def _register(session, case: AuditCase, kind: DatasetKind, lines: list[tuple[str, str]]) -> None:
    """A register of (reference, counterparty) lines, every one an ordinary sale."""
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind(kind.value),
        filename=f"{kind.value.lower()}.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=len(lines),
    )
    session.add(dataset)
    await session.flush()
    for index, (reference, counterparty) in enumerate(lines, start=1):
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index + 1,
                invoice_number=reference,
                invoice_date=date(2025, 11, 1),
                counterparty_name=counterparty,
                counterparty_tax_id=None,
                amount_excl_vat=Decimal("1000.00"),
                vat_charged=Decimal("150.00"),
                total_incl_vat=Decimal("1150.00"),
            )
        )
    await session.flush()


async def _sales(session, case, numbers=DOMESTIC + EXPORTS) -> None:
    await _register(session, case, DatasetKind.SALES_REGISTER, [(str(n), "A customer") for n in numbers])


async def _look(session, case, tool: str, **arguments):
    ctx = ToolContext(session=session, case_id=case.id)
    return await invoke(ctx, Capability.CHAT, tool, arguments)


class TestTheNumberingIsReadByTheEngine:
    async def test_each_series_comes_back_named_with_its_extent(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        assert call.ok, call.error
        by_name = {entry["series"]: entry for entry in call.result["series"]}
        assert set(by_name) == {"2502", "2503"}
        assert by_name["2502"]["first"] == "250200374"
        assert by_name["2502"]["last"] == "250200413"
        assert by_name["2502"]["present"] == 39

    async def test_an_absent_number_is_named_as_the_taxpayer_writes_it(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        domestic = next(entry for entry in call.result["series"] if entry["series"] == "2502")
        assert domestic["missing"] == 1
        assert domestic["absent"] == [{"from": "250200400", "to": "250200400", "count": 1}]

    async def test_the_export_listing_is_read_with_the_sales_register(self, session, case):
        """An export issued from the same sequence is not an absent invoice."""
        await _sales(session, case, DOMESTIC + [250300028, 250300030])
        await _register(session, case, DatasetKind.TAXPAYER_EXPORTS, [("250300029", "An importer")])

        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        assert call.result["populations_read"] == ["sales register", "export listing"]
        exports = next(entry for entry in call.result["series"] if entry["series"] == "2503")
        assert exports["missing"] == 0

    async def test_a_missing_export_listing_is_said(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        assert call.result["not_attached"]["files"] == ["export listing"]
        assert "reads as absent here" in call.result["not_attached"]["so"]

    async def test_a_purchase_register_can_be_read_supplier_by_supplier(self, session, case):
        """Two suppliers writing the same format are two numberings, not one
        with gaps between them."""
        await _register(
            session,
            case,
            DatasetKind.PURCHASE_REGISTER,
            [("INV-0101", "Supplier A"), ("INV-0102", "Supplier A"), ("INV-0907", "Supplier B")],
        )

        call = await _look(
            session, case, "invoice_sequence", dataset="PURCHASE_REGISTER", by_counterparty=True
        )

        parties = {entry["counterparty"]: entry for entry in call.result["series"]}
        assert parties["Supplier A"]["missing"] == 0
        assert parties["Supplier B"]["reads_as"].startswith("a single invoice")

    async def test_a_suppliers_gap_is_not_called_a_missing_purchase(self, session, case):
        """The numbers between two of a supplier's invoices to this taxpayer
        are ordinarily its invoices to somebody else."""
        await _register(
            session,
            case,
            DatasetKind.PURCHASE_REGISTER,
            [("INV-0101", "Supplier A"), ("INV-0109", "Supplier A")],
        )

        call = await _look(
            session, case, "invoice_sequence", dataset="PURCHASE_REGISTER", by_counterparty=True
        )

        assert "not a missing purchase" in call.result["whose_numbering"]

    async def test_the_taxpayers_own_numbering_carries_no_such_caveat(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        assert "whose_numbering" not in call.result

    async def test_a_document_that_is_not_a_register_is_refused(self, session, case):
        call = await _look(session, case, "invoice_sequence", dataset="VAT_RETURN")

        assert not call.ok
        assert "not a register" in call.error

    async def test_a_register_the_case_does_not_hold_says_so(self, session, case):
        call = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")

        assert call.ok
        assert call.result["series"] == []
        assert "holds no such register" in call.result["note"]


#: One numbering split between two of the taxpayer's own files: the register
#: holds most of it and the export listing the rest. Neither file is complete
#: on its own; together they leave nothing out.
REGISTER_HOLDS = [f"INV-{n}" for n in (1001, 1002, 1004, 1005, 1006, 1009, 1010)]
LISTING_HOLDS = [f"INV-{n}" for n in (1003, 1007, 1008)]


async def _split(session, case, register=REGISTER_HOLDS, listing=LISTING_HOLDS) -> None:
    if register:
        await _register(session, case, DatasetKind.SALES_REGISTER, [(ref, "A customer") for ref in register])
    if listing:
        await _register(
            session, case, DatasetKind.TAXPAYER_EXPORTS, [(ref, "An importer") for ref in listing]
        )


class TestANumberIsAbsentOnlyWhereNoFileHoldsIt:
    """A numbering read from one of the files it runs through.

    Asked about the export listing, the lookup read it alone and reported as
    absent every number the sales register held - and the chat put those to the
    auditor as possibly undeclared supplies. Which files share a numbering is
    declared once, by whose numbering it is, and is read whichever file is asked
    about.
    """

    async def test_asked_about_the_listing_it_reads_the_register_too(self, session, case):
        await _split(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="TAXPAYER_EXPORTS")

        assert call.ok, call.error
        assert call.result["populations_read"] == ["export listing", "sales register"]
        (series,) = call.result["series"]
        assert series["missing"] == 0
        assert series["absent"] == []
        assert (series["first"], series["last"], series["present"]) == ("INV-1001", "INV-1010", 10)

    async def test_either_file_asked_about_gives_one_reading(self, session, case):
        await _split(session, case)

        asked_register = await _look(session, case, "invoice_sequence", dataset="SALES_REGISTER")
        asked_listing = await _look(session, case, "invoice_sequence", dataset="TAXPAYER_EXPORTS")

        assert asked_register.result["series"] == asked_listing.result["series"]

    async def test_each_series_says_which_file_holds_how_many(self, session, case):
        await _split(session, case)

        call = await _look(session, case, "invoice_sequence", dataset="TAXPAYER_EXPORTS")

        (series,) = call.result["series"]
        assert series["held_in"] == {"export listing": 3, "sales register": 7}

    async def test_a_number_no_file_holds_is_still_absent(self, session, case):
        await _split(session, case, register=[ref for ref in REGISTER_HOLDS if ref != "INV-1005"])

        call = await _look(session, case, "invoice_sequence", dataset="TAXPAYER_EXPORTS")

        (series,) = call.result["series"]
        assert series["absent"] == [{"from": "INV-1005", "to": "INV-1005", "count": 1}]

    async def test_a_file_of_the_numbering_that_is_not_attached_is_named(self, session, case):
        await _split(session, case, register=[])

        call = await _look(session, case, "invoice_sequence", dataset="TAXPAYER_EXPORTS")

        assert call.result["populations_read"] == ["export listing"]
        assert call.result["not_attached"]["files"] == ["sales register"]

    async def test_a_suppliers_invoices_are_read_across_the_purchase_files(self, session, case):
        """A supplier's invoices to this taxpayer can sit in more than one of
        its purchase files, and are one numbering whichever holds them."""
        await _register(
            session,
            case,
            DatasetKind.PURCHASE_REGISTER,
            [("INV-0101", "Supplier A"), ("INV-0103", "Supplier A")],
        )
        await _register(session, case, DatasetKind.EXEMPT_PURCHASES, [("INV-0102", "Supplier A")])

        call = await _look(
            session, case, "invoice_sequence", dataset="PURCHASE_REGISTER", by_counterparty=True
        )

        (supplier,) = call.result["series"]
        assert supplier["missing"] == 0
        assert supplier["held_in"] == {"purchase register": 2, "exempt purchases listing": 1}

    async def test_without_the_supplier_a_purchase_file_stands_alone(self, session, case):
        """Across suppliers, references share no numbering however alike their
        prefixes look - so nothing else is read in with them."""
        await _register(session, case, DatasetKind.PURCHASE_REGISTER, [("INV-0101", "Supplier A")])
        await _register(session, case, DatasetKind.EXEMPT_PURCHASES, [("INV-0102", "Supplier B")])

        call = await _look(session, case, "invoice_sequence", dataset="PURCHASE_REGISTER")

        assert call.result["populations_read"] == ["purchase register"]
        assert "not_attached" not in call.result


class TestTheValidationChecksAreReachable:
    async def test_a_named_check_comes_back_with_what_it_found(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "validation_checks", rule_ids=["SEQ-001"])

        assert call.ok, call.error
        (check,) = call.result["checks"]
        assert check["status"] == RuleStatus.EXCEPTION.value
        assert [failure["reference"] for failure in check["failures"]] == ["250200400"]

    async def test_a_listing_says_what_is_still_waiting_for_a_document(self, session, case):
        await _sales(session, case)

        call = await _look(session, case, "validation_checks")

        assert any(check["rule_id"] == "SEQ-001" for check in call.result["checks"])
        assert call.result["waiting_for_documents"], "a case with one register is waiting on others"

    async def test_an_unknown_check_is_refused_by_name(self, session, case):
        call = await _look(session, case, "validation_checks", rule_ids=["SEQ-999"])

        assert not call.ok
        assert "SEQ-999" in call.error

    async def test_nothing_the_chat_can_reach_writes(self):
        names = {tool.name for tool in tools_for(Capability.CHAT)}

        assert {"invoice_sequence", "validation_checks"} <= names
        assert not any(tool.mutates for tool in tools_for(Capability.CHAT))


class TestARuleSaysWhyItDidNotLook:
    async def _round(self, session, case) -> InvestigationRound:
        round_ = InvestigationRound(
            case_id=case.id,
            round_number=1,
            trigger=RoundTrigger.INITIAL,
            status=RoundStatus.COMPLETED,
            started_at=datetime(2026, 1, 5, tzinfo=UTC),
            finished_at=datetime(2026, 1, 5, tzinfo=UTC),
        )
        session.add(round_)
        await session.flush()
        return round_

    async def test_the_reason_comes_back_with_the_status(self, session, case):
        round_ = await self._round(session, case)
        reason = "No invoice-number series long enough to test: the longest holds 3 invoice(s)."
        session.add(
            RuleResult(
                round_id=round_.id,
                rule_code="PR-SEQ-001",
                rule_name="Purchase invoice numbering runs without gaps",
                category=RuleCategory.PATTERN,
                status=RuleStatus.NOT_RUN,
                severity=Severity.MEDIUM,
                records_evaluated=0,
                records_affected=0,
                metrics={},
                skipped_reason=reason,
                summary=reason,
            )
        )
        await session.flush()
        ctx = ToolContext(session=session, case_id=case.id, round_id=round_.id, round_number=1)

        call = await invoke(ctx, Capability.CHAT, "rule_exceptions", {"rule_code": "PR-SEQ-001"})

        assert call.result["status"] == "NOT_RUN"
        assert call.result["why_not_run"] == reason

    async def test_a_validation_check_is_not_reported_as_one_that_did_not_run(self, session, case):
        round_ = await self._round(session, case)
        ctx = ToolContext(session=session, case_id=case.id, round_id=round_.id, round_number=1)

        call = await invoke(ctx, Capability.CHAT, "rule_exceptions", {"rule_code": "SEQ-001"})

        assert "did not run" not in call.result["note"]
        assert "validation_checks" in call.result["note"]


class TestAReferenceQuotedWholeIsAReference:
    def _context(self) -> CaseContext:
        return CaseContext(
            case=CaseFacts(
                case_id=uuid.uuid4(),
                case_number="VAT-2026-09611",
                taxpayer_name="Example Plastics Co",
                tax_identification_number="3009876543",
                period_from=None,
                period_to=None,
                status="UNDER_AUDIT",
                creation_reason="Risk selection",
            ),
            documents=DocumentFacts(),
        )

    async def test_an_invoice_the_case_holds_is_not_a_figure(self):
        shown = [{"rows": [{"reference": "2025-11-000168", "counterparty": "Supplier 1"}]}]

        report = check_numbers(
            "Supplier 1 billed 2025-11-000168, then nothing.", self._context(), extra=shown
        )

        assert report.clean, report.explain()

    async def test_its_digits_alone_are_still_a_figure_nobody_measured(self):
        shown = [{"rows": [{"reference": "2025-11-000168"}]}]

        report = check_numbers("The gap is 000168, which matters.", self._context(), extra=shown)

        assert not report.clean
        assert report.explain() == "It quoted 000168, which is not a figure this case holds."

    async def test_a_held_reference_does_not_swallow_the_front_of_a_longer_one(self):
        shown = [{"reference": "INV-000150"}]

        report = check_numbers("Invoice INV-0001500000 was found.", self._context(), extra=shown)

        assert not report.clean


# --------------------------------------------------------------- end to end
class Scripted(LLMAdapter):
    """A model that says what the test told it to, in order."""

    name = "scripted"

    def __init__(self, *turns) -> None:
        self._turns = list(turns)
        self.requests: list = []

    async def complete(self, request) -> CompletionResult:
        self.requests.append(request)
        text, calls = self._turns[min(len(self.requests) - 1, len(self._turns) - 1)]
        return CompletionResult(text=text, model="scripted", tool_calls=calls)

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover - never called
        raise AssertionError("the chat does not embed")


def _service(*turns) -> LLMService:
    return LLMService(
        LLMSettings(
            llm_target="echo", llm_default_model="scripted-model", llm_capabilities="json_output,tool_calling"
        ),
        adapter=Scripted(*turns),
        trace_sink=InMemoryTraceSink(),
    )


def _answer(lead: str, *points: str) -> tuple[str, tuple]:
    return json.dumps({"answer": lead, "points": list(points), "citations": [], "answered": True}), ()


class TestTheConversationTheAuditorHad:
    QUESTION = "Are the invoices in the sales register sequenced? Is there any missing invoice?"

    def _context(self, case) -> CaseContext:
        return CaseContext(
            case=CaseFacts(
                case_id=case.id,
                case_number=case.case_number,
                taxpayer_name="Example Plastics Co",
                tax_identification_number="3009876543",
                period_from=case.tax_period_from,
                period_to=case.tax_period_to,
                status="UNDER_AUDIT",
                creation_reason="Risk selection",
            ),
            documents=DocumentFacts(),
        )

    async def test_an_answer_built_on_the_reading_is_shown(self, session, case):
        await _sales(session, case)
        looked = (
            '{"looking": true}',
            (ToolRequest(id="t1", name="invoice_sequence", arguments={"dataset": "SALES_REGISTER"}),),
        )
        answered = _answer(
            "One invoice number is absent: 250200400, in the 2502 series.",
            "The 2502 series runs from 250200374 to 250200413 with 39 invoices present.",
            "The 2503 series runs from 250300028 to 250300032 with none absent.",
        )

        answer = await chat.ask(
            session,
            case_id=case.id,
            question=self.QUESTION,
            context=self._context(case),
            llm=_service(looked, answered),
        )

        assert not answer.unanswered, answer.body
        assert "250200400" in answer.body
        assert "have not shown it" not in answer.body
        assert [call.tool for call in answer.tool_calls] == ["invoice_sequence"]

    async def test_the_same_series_worked_out_without_looking_is_still_withheld(self, session, case):
        """The guard was right the first time, and stays right."""
        await _sales(session, case)
        guessed = _answer("The register runs in series 2502 and 2503, with 250200400 absent.")

        answer = await chat.ask(
            session,
            case_id=case.id,
            question=self.QUESTION,
            context=self._context(case),
            llm=_service(guessed, guessed),
        )

        assert answer.unanswered
        assert "have not shown it" in answer.body
