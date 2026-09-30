"""Sixty-seven decisions, and no screen that said so.

Article 50 produced nothing on a school's purchase register, and every layer
reported that honestly. `PR-BLK-001` declined: seventy-eight Arabic
descriptions, a seven-word English fallback list, nothing matched, so the check
said it had read nothing rather than found nothing. Correct, and a dead end.

What it was waiting for was a decision on sixty-seven distinct descriptions -
gifts, an Eid ice-cream cart, a kindergarten party, an employee's mobile bill,
twelve months of vehicle insurance. The screen holding those decisions existed
and worked. Three things between them made it unreachable.

**It drew nothing while it worked.** The view was produced by a route that read
the register first - a live model call over every unanswered description - and
the panel renders nothing at all until that resolves. So a slow reading and an
empty queue were the same screen: blank. The reading is its own call now, and
the panel draws from what is stored before asking for one.

**It called the queue a limitation of the file.** The only chip that said
anybody was waiting counted descriptions a model had read and the auditor had
not agreed. With nothing read that count is zero, and what showed instead was
"67 the check cannot speak to" - which reads as something wrong with the
register. It is not. Unread and read-but-unagreed are two states of one thing:
a decision the check needs and does not have, from the person reading the
screen.

**Nothing outside the panel counted it.** The number existed only inside the
panel that held it, so the only way to discover the queue was to scroll to the
thing you would have to already know about. It is on the summary now, which is
what the tab bar and the section chips are drawn from.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import deductibility_service, receipts_service
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import Dataset, RegisterRow
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Real wordings from the register that found this, in the language it is
#: written in. A test that proved the count on English rows would prove the
#: opposite of what broke.
ARABIC = [
    "اقفال عهدة موظف لشراء لوازم فعالية الحج و حفلة رياض الأطفال",
    "قيمة عربة الايسكريم و بانكيك في احتفال العيد",
    "سداد فاتورة جوال المدرسة الخاص بموظف لشهر مارس 2025",
    "قيمة تامين سيارة من 14-5-2025 حتى 13-5-2026",
    "سداد الدفعة الثالثة 25% من عقد للتأمين الطبي",
]


async def case_with_purchases(session, descriptions: list[str]) -> AuditCase:
    taxpayer = Taxpayer(
        name="A School",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number="VAT-2026-09600",
        taxpayer_id=taxpayer.id,
        creation_reason="Pending decisions test",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.PURCHASE_REGISTER,
        filename="purchases.xlsx",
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
        kind=DatasetKind.PURCHASE_REGISTER,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    session.add_all(
        [
            RegisterRow(
                dataset_id=dataset.id,
                row_number=index + 1,
                description=text,
                amount_excl_vat=Decimal("1000.00"),
                vat_charged=Decimal("150.00"),
            )
            for index, text in enumerate(descriptions)
        ]
    )
    await session.flush()
    return case


@pytest.mark.asyncio
class TestTheCountThatSaysSomebodyIsWaiting:
    async def test_a_description_nobody_has_read_is_still_your_decision(self, session):
        """The whole defect in one assertion. Nothing has read these, so the
        old count - readings awaiting agreement - was zero, and the screen
        reported nobody waiting on anything."""
        case = await case_with_purchases(session, ARABIC)
        assert await deductibility_service.pending(session, case.id) == len(ARABIC)

    async def test_it_counts_wordings_rather_than_rows(self, session):
        """Rule 4 at this layer: one decision per distinct description, however
        many lines carry it. Four identical party lines are one question."""
        case = await case_with_purchases(session, [ARABIC[0]] * 4 + [ARABIC[1]])
        assert await deductibility_service.pending(session, case.id) == 2

    async def test_a_case_with_no_register_is_waiting_on_nothing(self, session):
        case = await case_with_purchases(session, [])
        assert await deductibility_service.pending(session, case.id) == 0

    async def test_it_calls_no_model(self, session, monkeypatch):
        """It is drawn on every page load. A count that cost a model call would
        either be dropped or make the page wait on one - which is the defect
        this was written to remove, reintroduced one layer up."""
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the pending count reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        case = await case_with_purchases(session, ARABIC)
        assert await deductibility_service.pending(session, case.id) == len(ARABIC)

    async def test_the_deposits_are_counted_the_same_way(self, session):
        """Same shape, same definition, and zero where no statement is on the
        case - so the two queues can be added into one number."""
        case = await case_with_purchases(session, ARABIC)
        assert await receipts_service.pending(session, case.id) == 0


@pytest.mark.asyncio
class TestTheScreenDrawsBeforeAModelAnswers:
    """The route split, through HTTP, because that is where the defect lived."""

    async def test_the_view_answers_without_reading(self, client, case_id, monkeypatch):
        """A GET that reads the register first cannot return until a model has
        answered, and the panel renders nothing until the GET returns."""
        from app.investigation import deductibility_service as service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the view reached the reading")

        monkeypatch.setattr(service, "run", refuse)
        got = await client.get(f"/api/cases/{case_id}/investigation/purchases")
        assert got.status_code == 200
        assert got.json()["wordings"] == []

    async def test_the_reading_is_its_own_call(self, client, case_id):
        asked = await client.post(f"/api/cases/{case_id}/investigation/purchases/read")
        assert asked.status_code == 200
        assert "wordings" in asked.json()

    async def test_the_deposits_view_answers_without_reading(self, client, case_id, monkeypatch):
        from app.investigation import receipts_service as service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the view reached the reading")

        monkeypatch.setattr(service, "run", refuse)
        assert (await client.get(f"/api/cases/{case_id}/investigation/receipts")).status_code == 200

    async def test_the_deposits_reading_is_its_own_call(self, client, case_id):
        asked = await client.post(f"/api/cases/{case_id}/investigation/receipts/read")
        assert asked.status_code == 200
        assert "wordings" in asked.json()


@pytest.mark.asyncio
class TestTheSummaryCarriesIt:
    """So the tab bar and the section chips have something to draw."""

    async def test_a_case_with_nothing_attached_is_waiting_on_nothing(self, client, case_id):
        got = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert got["pending_decisions"] == {
            "purchase_descriptions": 0,
            "bank_deposits": 0,
            # Every queue, not these two added up. The badge and the control
            # that runs the investigation both state this number, and the two
            # named above are inside it - see
            # ``test_the_readings_are_settled_before_the_round``.
            "readings": 0,
        }

    async def test_an_unread_register_reaches_the_summary(self, client, case_id, pack):
        """The number an auditor sees before they have gone looking for it."""
        from .conftest import attach

        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        got = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        assert got["pending_decisions"]["purchase_descriptions"] > 0
