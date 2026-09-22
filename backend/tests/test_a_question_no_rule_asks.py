"""The auditor asks something the rules do not test.

"Is rule 22 satisfied?" the Copilot could always answer: the rule ran, the
result is in the snapshot, and the exceptions behind it open through a tool.
"Does every invoice above ten thousand carry a supplier identifier?" it could
not. Nothing tests that, and the two things it could reach for are both wrong -
a sample of twenty-five lines answers a different question, and working the
figure out in its head is the arithmetic rule 3 forbids.

So the model frames the question and the engine that runs every other probe
answers it. The division is the one the whole AI layer rests on: the model
chooses what to ask, Python computes what it comes to.

Nothing is stored. `engine.execute` was always pure - the writing in
`run_probe` lives in that handler, not in the engine - so the property that
makes a conversation safe to leave open survives: it can look at anything and
change nothing.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.tools import Capability, ToolContext, invoke, tools_for
from app.domain.documents import DocumentKind
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import Dataset, RegisterRow
from app.models import AuditCase, CaseDocument, Taxpayer

pytestmark = pytest.mark.asyncio

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
async def case(session) -> AuditCase:
    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    record = AuditCase(
        case_number="VAT-2026-09500",
        taxpayer_id=taxpayer.id,
        creation_reason="Risk selection",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


async def _sales(session, case: AuditCase, rows: list[tuple[str, str, str | None]]) -> None:
    """A sales register: (net, vat, customer tax id)."""
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.SALES_REGISTER,
        filename="sales.xlsx",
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
        kind=DatasetKind.SALES_REGISTER,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=len(rows),
    )
    session.add(dataset)
    await session.flush()
    for index, (net, vat, counterparty) in enumerate(rows, start=1):
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index,
                invoice_number=f"INV-{index:04d}",
                invoice_date=date(2025, 2, 1),
                counterparty_name="A customer",
                counterparty_tax_id=counterparty,
                amount_excl_vat=Decimal(net),
                vat_charged=Decimal(vat),
                total_incl_vat=Decimal(net) + Decimal(vat),
            )
        )
    await session.flush()


def _spec(**overrides) -> dict:
    spec = {"dataset": "SALES_REGISTER", "shape": "COUNT"}
    spec.update(overrides)
    return spec


class TestTheEngineAnswersAndTheModelDoesNot:
    async def test_a_question_nothing_tests_gets_an_exact_answer(self, session, case):
        await _sales(
            session,
            case,
            [("15000.00", "2250.00", "300000000000003"), ("20000.00", "3000.00", None)],
        )
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(
            ctx,
            Capability.CHAT,
            "measure",
            {
                "question": "How many invoices carry no customer tax identifier?",
                "spec": _spec(where=[{"field": "counterparty_tax_id", "op": "is_null"}]),
            },
        )

        assert call.ok, call.error
        assert call.result["measured"] == "1"
        assert call.result["rows_evaluated"] == 2

    async def test_it_measures_the_population_and_not_a_sample(self, session, case):
        """The reason this exists rather than `sample_rows`.

        Twenty-five lines off a register of four thousand answers "show me some
        examples". The auditor asked "is this true of all of them", and only
        one of those two questions has a number for an answer.
        """
        await _sales(session, case, [("100.00", "15.00", None)] * 60)
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(
            ctx,
            Capability.CHAT,
            "measure",
            {"spec": _spec(where=[{"field": "counterparty_tax_id", "op": "is_null"}])},
        )

        assert call.result["measured"] == "60"
        assert call.result["rows_evaluated"] == 60

    async def test_the_answer_says_which_question_produced_it(self, session, case):
        """Read off the parsed probe, not off the model restating its own spec."""
        await _sales(session, case, [("100.00", "15.00", None)])
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(ctx, Capability.CHAT, "measure", {"spec": _spec()})

        assert call.result["measured_question"]
        assert "sales" in call.result["measured_question"].lower()


class TestNothingIsWritten:
    async def test_the_question_does_not_join_the_case(self, session, case):
        """A conversation that can add to the case is one that adds to it by
        accident, and the audit trail would record it as the auditor's act."""
        from sqlalchemy import func, select

        from app.investigation.models import CaseProbe

        await _sales(session, case, [("100.00", "15.00", None)])
        ctx = ToolContext(session=session, case_id=case.id)

        await invoke(ctx, Capability.CHAT, "measure", {"spec": _spec()})

        stored = await session.scalar(select(func.count()).select_from(CaseProbe))
        assert stored == 0

    async def test_no_tool_the_conversation_holds_writes_anything(self):
        assert not any(tool.mutates for tool in tools_for(Capability.CHAT))

    async def test_the_conversation_still_cannot_propose_a_probe(self):
        """Measuring is not proposing. `run_probe` persists a question against
        the case for an auditor to see and dismiss; this answers one and
        forgets it."""
        names = {tool.name for tool in tools_for(Capability.CHAT)}

        assert "measure" in names
        assert "run_probe" not in names

    async def test_a_drafter_gets_neither(self):
        assert tools_for(Capability.DRAFTING) == ()


class TestAQuestionItCannotAnswer:
    async def test_a_spec_the_parser_refuses_is_not_approximated(self, session, case):
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(
            ctx,
            Capability.CHAT,
            "measure",
            {"spec": _spec(shape="SUM", measure="hs_code")},
        )

        assert not call.ok
        assert call.error

    async def test_a_document_the_case_does_not_hold_comes_back_not_run(self, session, case):
        """Not zero. A question asked of a file nobody supplied has not been
        answered, and a model shown `0` will read it as a clean result."""
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(ctx, Capability.CHAT, "measure", {"spec": _spec()})

        assert call.ok
        assert call.result["status"] == "NOT_RUN"
        assert call.result["not_run_because"]
        assert call.result["measured"] is None

    async def test_a_spec_that_is_not_an_object_is_refused(self, session, case):
        ctx = ToolContext(session=session, case_id=case.id)

        call = await invoke(ctx, Capability.CHAT, "measure", {"spec": "count the invoices"})

        assert not call.ok


class TestTheFigureIsQuotable:
    async def test_what_it_returns_is_admissible_to_the_number_guard(self, session, case):
        """Otherwise the Copilot measures correctly and is then refused for
        quoting its own result, which reads to an auditor as a broken feature.
        """
        from app.ai.context import CaseContext, CaseFacts
        from app.ai.guards import check_numbers

        await _sales(session, case, [("100.00", "15.00", None)] * 7)
        ctx = ToolContext(session=session, case_id=case.id)
        call = await invoke(ctx, Capability.CHAT, "measure", {"spec": _spec()})

        allowed = [str(value) for value in call.result.values()]
        context = CaseContext(
            case=CaseFacts(
                case_id=uuid.uuid4(),
                case_number="VAT-2026-09500",
                taxpayer_name="Example Trading Co",
                tax_identification_number="3001234567",
                period_from=None,
                period_to=None,
                status="UNDER_AUDIT",
                creation_reason="",
            )
        )

        assert check_numbers("7 invoices were counted.", context, extra=allowed).clean
