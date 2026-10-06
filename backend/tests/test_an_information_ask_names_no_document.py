"""The audit report, on a case where somebody asked the taxpayer a question.

A request item carries a document kind, except on an information ask, where it
is null on purpose - a question about the Q3 transfer names no document, and
inventing one so the column could stay non-nullable would put a file into the
matching pass that nobody ever asked for. The model says exactly that, and the
screens that list requests were written for it.

`report_extras` was not. It built each line as

    DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)

and Python evaluates a default argument before the call it is a default for, so
the fallback ran whether or not the lookup needed it. One information ask on a
case therefore failed the whole audit report with an AttributeError - not the
line, the report - and the auditor was told to go and read a server log.

What such an item has is the question's own words, and that is what it asked
for. The same unguarded read is fixed in the tool that lists outstanding
requests to the investigator, where it would have taken down the tool rather
than the item.
"""

import uuid
from datetime import date

from app.domain.documents import DocumentKind
from app.investigation.enums import AskKind, RequestItemStatus, RequestStatus
from app.investigation.models import RequestItem, TaxpayerRequest
from app.investigation.service import _asked_for, report_extras
from app.models import AuditCase, Taxpayer


def item(**kwargs) -> RequestItem:
    defaults = dict(
        request_id=uuid.uuid4(),
        ask_kind=AskKind.DOCUMENT,
        document_kind=DocumentKind.SALES_REGISTER,
        description="The sales register for the period",
        status=RequestItemStatus.OUTSTANDING,
    )
    defaults.update(kwargs)
    return RequestItem(**defaults)


def question(text: str) -> RequestItem:
    """An information ask: no document kind, and the question is the ask."""
    return item(ask_kind=AskKind.INFORMATION, document_kind=None, description=text)


class TestWhatOneItemAskedFor:
    def test_a_document_ask_is_named_by_its_kind(self):
        assert _asked_for(item()) == "Sales Register"

    def test_an_information_ask_is_named_by_its_question(self):
        assert _asked_for(question("Explain the SAR 284,460 credit note.")) == (
            "Explain the SAR 284,460 credit note."
        )

    def test_it_does_not_raise_where_the_kind_is_absent(self):
        """The whole defect in one line: reading the kind unconditionally."""
        assert _asked_for(question("Why was the machine imported in October?"))

    def test_a_question_with_no_words_still_names_something(self):
        assert _asked_for(question("   ")) == "An information request"

    def test_a_long_question_is_trimmed_to_a_line(self):
        asked = _asked_for(question("Explain " + "the transfer " * 40))

        assert len(asked) <= 120
        assert asked.endswith("...")

    def test_the_words_are_flattened_so_a_pasted_question_stays_one_line(self):
        assert _asked_for(question("Explain\n  the  Q3\ttransfer.")) == "Explain the Q3 transfer."


class TestTheReportSurvivesOne:
    async def _case(self, session) -> uuid.UUID:
        tin = f"30{uuid.uuid4().int % 10**8:08d}"
        taxpayer = Taxpayer(
            name="XYZ Trading Co.",
            tin=tin,
            vat_number=f"{tin}00103",
            contact_phone="+966500000000",
            contact_address="Riyadh",
            email="t@example.invalid",
        )
        session.add(taxpayer)
        await session.flush()
        case = AuditCase(
            case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
            taxpayer_id=taxpayer.id,
            creation_reason="Information ask test",
            tax_period_from=date(2025, 10, 1),
            tax_period_to=date(2025, 12, 31),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(case)
        await session.flush()
        request = TaxpayerRequest(
            case_id=case.id,
            request_number="REQ-001",
            status=RequestStatus.DRAFT,
        )
        session.add(request)
        await session.flush()
        session.add(item(request_id=request.id))
        session.add(
            item(
                request_id=request.id,
                ask_kind=AskKind.INFORMATION,
                document_kind=None,
                description="Explain the SAR 284,460 credit note.",
            )
        )
        await session.flush()
        return case.id

    async def test_the_report_is_built_rather_than_failing(self, session):
        case_id = await self._case(session)

        extras = await report_extras(session, case_id)

        assert isinstance(extras, dict)

    async def test_and_the_question_is_listed_beside_the_document(self, session):
        case_id = await self._case(session)

        listed = (await report_extras(session, case_id))["documents"]

        assert any("Sales Register" in line for line in listed)
        assert any("284,460 credit note" in line for line in listed)


class TestTheToolThatListsOutstandingRequests:
    """The same unguarded read, on the surface the investigator calls."""

    def test_it_reads_the_kind_only_where_there_is_one(self):
        import pathlib

        source = pathlib.Path("app/ai/tools.py").read_text()

        assert '"document_kind": item.document_kind.value if item.document_kind else None' in source
