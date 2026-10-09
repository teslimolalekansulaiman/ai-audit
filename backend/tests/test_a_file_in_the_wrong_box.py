"""The auditor drops a VAT return on the sales register card.

A drop target is a guess about a file nobody has opened. The taxpayer chose
what to send, the auditor chose where it looked like it went, and neither of
those is a reading of the file.

The engine already refused the obvious version of this: a sheet whose columns
confidently read as something else is held for a person. What it did not refuse
was the quiet version. A VAT return whose tab is named "Sheet1" read as nothing
in particular - the words "sales" and "purchases" in its box descriptions
scored the two registers equally and neither won - so nothing confidently
contradicted the card, and it was filed as a sales register in silence. A whole
population then sits on the wrong side of the return, and no later rule can
notice: every rule reads a coherent register that happens to be the wrong one.

So the card has to be *supported* by the sheet, not merely escape being
contradicted by it. Measured at the bar the confirmation check already uses,
so the platform cannot propose a kind it would then object to.

**That rule is what this file holds, and it is not the same as the gap that
prompted it.** The sheet below is placed now - the box list learned the
wordings a real return is written in, so three of its labels match and it reads
as a return rather than as a tie between two registers. Every guarantee here
survives that: the sheet still does not get filed on the card's say-so, by the
better route of the engine being able to say what it is.
"""

import io

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.classify import (
    SUPPORTED,
    VERIFIABLE,
    Consistency,
    ConsistencyReport,
    check_consistency,
    classify_sheet,
    classify_workbook,
)
from app.investigation.ingestion import _against_the_card

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def book(tab: str, rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = tab
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


#: Box labels down a column with the figures beside them. The shape of every
#: return, and nothing in it is an invoice.
RETURN_ROWS = [
    ["Box", "Description", "Amount"],
    ["1", "Standard rated sales", 1500000],
    ["2", "Zero rated domestic sales", 0],
    ["7", "Standard rated purchases", 674530],
    ["11", "Total VAT due", 225000],
]

SALES_ROWS = [
    ["Invoice No", "Invoice Date", "Customer Name", "Customer VAT No", "Amount Excl VAT", "VAT", "Total"],
    ["INV-0001", "2025-01-04", "Acme Co", "300000000000003", 1000, 150, 1150],
]

BANK_ROWS = [
    ["Date", "Description", "Debit", "Credit", "Balance"],
    ["2025-01-04", "Transfer from Acme", 0, 1150, 51150],
]


def _held(data: bytes, stated: DocumentKind) -> bool:
    """Whether the upload path holds this sheet rather than filing it.

    Asked of the upload's own judgement rather than of a copy of its rule. The
    copy kept the rule the upload used to apply after the upload stopped
    applying it, and went on passing.
    """
    found = classify_workbook(data)[0]
    contradicted, unsupported, _ = _against_the_card(data, found, stated)
    return contradicted or unsupported


class TestTheQuietVersion:
    """A file the engine cannot place, filed on somebody's say-so."""

    async def test_an_untitled_return_is_no_longer_filed_as_a_register(self):
        assert _held(book("Sheet1", RETURN_ROWS), DocumentKind.SALES_REGISTER)

    async def test_and_the_sheet_reads_as_the_return_it_is(self):
        """It used to read as nothing, and that was the gap rather than a
        property worth keeping.

        No reading won, so none contradicted the card, so the sheet was filed
        on somebody's say-so. What was missing was in the box list: it carried
        "standard rated domestic purchases" where returns are written "standard
        rated purchases", and a wording longer than the form's can never match.
        Three labels match now, and the sheet says what it is.
        """
        found = classify_sheet("Sheet1", RETURN_ROWS)

        assert found.kind is DocumentKind.VAT_RETURN
        assert found.supports == frozenset({DocumentKind.VAT_RETURN})

    async def test_a_titled_return_is_held_too(self):
        assert _held(book("VAT Return Q1 2025", RETURN_ROWS), DocumentKind.SALES_REGISTER)

    async def test_the_message_says_what_it_does_read_as(self):
        """Not "it reads as nothing", when it reads as something.

        Telling an auditor the sheet says nothing about itself, at the moment
        they are deciding what it is, would be the platform misreporting its own
        evidence. It now reads as a return outright, so the card is contradicted
        rather than merely unsupported - a stronger answer to the same question,
        and the sheet is held either way.
        """
        report = check_consistency("VAT Return Q1 2025", RETURN_ROWS, DocumentKind.SALES_REGISTER)

        assert report.verdict is Consistency.CONTRADICTED
        assert report.suggests is DocumentKind.VAT_RETURN
        assert "vat return" in report.reason
        assert "does not read as anything else" not in report.reason


class TestWhatMustStillGoThrough:
    """A guard that holds correct files is one somebody switches off."""

    async def test_a_real_register_on_its_own_card_is_filed(self):
        assert not _held(book("Sheet1", SALES_ROWS), DocumentKind.SALES_REGISTER)

    async def test_the_two_registers_share_columns_and_that_is_allowed(self):
        """A purchase register reads respectably as a sales register.

        Holding on that would hold almost every register. What separates them
        is one reading *better*, which is the contradiction check's job.
        """
        found = classify_sheet("Sheet1", SALES_ROWS)

        assert DocumentKind.SALES_REGISTER in found.supports
        assert DocumentKind.PURCHASE_REGISTER in found.supports

    async def test_a_kind_with_no_expected_shape_is_taken_at_its_word(self):
        """A contract, a payment confirmation, a schedule built by hand.

        Inventing a shape for these would block legitimate uploads, so the
        claim stands - the same exemption the confirmation check makes.
        """
        assert DocumentKind.OTHER not in VERIFIABLE
        assert not _held(
            book("Sheet1", [["Clause", "Wording"], ["1", "The parties agree"]]), DocumentKind.OTHER
        )


class TestTheLoudVersionStillWorks:
    async def test_a_bank_statement_on_the_sales_card_is_held(self):
        assert _held(book("Sheet1", BANK_ROWS), DocumentKind.SALES_REGISTER)

    async def test_and_it_is_held_for_naming_what_it_reads_as(self):
        report = check_consistency("Sheet1", BANK_ROWS, DocumentKind.SALES_REGISTER)

        assert report.verdict is Consistency.CONTRADICTED
        assert report.suggests is DocumentKind.BANK_STATEMENT


class TestLookedAndFoundNothingIsNotDidNotLook:
    """The distinction the whole engine rests on, at the one place it decides
    whether a document is filed."""

    async def test_an_unreadable_sheet_is_unsupported_not_unverified(self):
        report = check_consistency("Sheet1", [["Clause", "Wording"], ["1", "x"]], DocumentKind.SALES_REGISTER)

        assert report.verdict is Consistency.UNSUPPORTED
        assert report.blocks

    async def test_a_kind_nothing_can_be_checked_against_stays_silent(self):
        report = check_consistency("Sheet1", SALES_ROWS, DocumentKind.OTHER)

        assert report.verdict is Consistency.UNVERIFIED
        assert not report.blocks

    async def test_an_empty_sheet_is_not_an_objection(self):
        report = check_consistency("Sheet1", [], DocumentKind.SALES_REGISTER)

        assert report.verdict is Consistency.UNVERIFIED
        assert not report.blocks

    async def test_exactly_the_two_verdicts_that_looked_have_to_be_answered(self):
        """Neither is a veto - an auditor overrules either by saying why - and
        neither of the other two may ever stand in an auditor's way."""
        blocking = {
            verdict
            for verdict in Consistency
            for report in [ConsistencyReport(verdict, DocumentKind.SALES_REGISTER, "")]
            if report.blocks
        }

        assert blocking == {Consistency.CONTRADICTED, Consistency.UNSUPPORTED}


class TestOneScorerNotTwo:
    async def test_the_upload_and_the_confirmation_measure_the_same_thing(self):
        """Two scorers would eventually disagree, and the disagreement would
        surface as the platform objecting to a kind it had just proposed."""
        found = classify_sheet("Sheet1", SALES_ROWS)
        report = check_consistency("Sheet1", SALES_ROWS, DocumentKind.SALES_REGISTER)

        assert (DocumentKind.SALES_REGISTER in found.supports) == (report.verdict is Consistency.CONSISTENT)

    async def test_support_is_the_bar_the_confirmation_check_declares(self):
        assert SUPPORTED == 0.30


@pytest.mark.asyncio
class TestThroughTheRealUpload:
    async def test_the_sheet_does_not_reach_the_sales_register(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=[("files", ("q1-return.xlsx", book("Sheet1", RETURN_ROWS), XLSX))],
        )

        assert response.status_code == 201, response.text
        body = response.json()
        assert not body["rejected"], "the file is evidence and belongs on the case"
        assert [sheet["document_kind"] for sheet in body["detected"]] == [None]

    async def test_the_auditor_is_told_which_card_it_was_dropped_on(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=[("files", ("q1-return.xlsx", book("Sheet1", RETURN_ROWS), XLSX))],
        )

        reason = response.json()["detected"][0]["reason"]
        assert "Filed as sales register" in reason
        assert "nothing in this sheet's columns says it is one" in reason

    async def test_confirming_it_anyway_needs_a_reason(self, client, case_id):
        await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=[("files", ("q1-return.xlsx", book("Sheet1", RETURN_ROWS), XLSX))],
        )
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        sheet_id = summary["unassigned"][0]["id"]

        refused = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={"document_kind": "SALES_REGISTER"},
        )
        assert refused.status_code == 409, refused.text

        accepted = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet_id}",
            json={
                "document_kind": "SALES_REGISTER",
                "override_reason": "Confirmed with the taxpayer: the tab is mislabelled.",
            },
        )
        assert accepted.status_code == 200, accepted.text

    async def test_a_register_on_its_own_card_still_lands(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "SALES_REGISTER"},
            files=[("files", ("sales.xlsx", book("Sheet1", SALES_ROWS), XLSX))],
        )

        assert [sheet["document_kind"] for sheet in response.json()["detected"]] == ["SALES_REGISTER"]
