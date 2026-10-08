"""A list of deposits with no dates is still the credit side of the account.

A construction company sent its deposits as two columns, المبلغ and الوصف - the
amount and what it was - and no dates. Nothing could read it. The date was
required, so no row of the sheet scored as a header ("No header row could be
identified"), and the amount column was not recognised either: the English
"amount" was on the deposit side's vocabulary and the Arabic was not. Every
bank check, and rule 22's comparison of receipts against declared sales, then
said the statement had not been provided.

The date is still required of a statement and still reported missing from a
listing. What changed is that a sheet carrying deposit amounts may be read
without it: rule 22 is asked of exactly the credit side, and every check that
needs a date declines and names it. And so a date column under a heading the
vocabulary does not know is not quietly read past, a column whose cells are
dates is offered for the date.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.mapper import Resolution, find_header_row
from app.ingest.statements import parse_bank_statement
from app.ingest.tabular import parse_rows
from app.investigation.enums import RuleStatus
from app.rules.registry import all_rules, execute

from .spec_fixtures import bank, bank_line, case

D = Decimal
BANK = DocumentKind.BANK_STATEMENT

LISTING = [
    [None, None, None],
    [None, "المبلغ ", "الوصف "],
    [None, 88695.65, "استرداد ضريبة "],
    [None, 50000, "حوالة من المالك "],
    [None, 1350000, "حوالة من المالك "],
    [None, 65217.39, "استرداد ضريبة "],
]


def _book(rows) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Bank Deposits")
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class TestTheListingIsRead:
    def test_its_header_row_is_found(self):
        assert find_header_row(LISTING, BANK) == 1

    def test_its_deposits_are_read_with_the_date_reported_missing(self):
        parsed = parse_bank_statement(_book(LISTING), "Bank Deposits")
        assert parsed.error is None
        assert [line.deposit_amount for line in parsed.lines] == [
            D("88695.65"),
            D("50000.00"),
            D("1350000.00"),
            D("65217.39"),
        ]
        assert all(line.transaction_date is None for line in parsed.lines)
        assert "transaction_date" in parsed.missing_fields

    def test_a_listing_with_no_amount_is_still_not_a_statement(self):
        """What excuses the date is the deposits; a list of words is nothing."""
        words = [["الوصف", "الملاحظات"], ["حوالة", "x"], ["استرداد", "y"]]
        assert find_header_row(words, BANK) is None


class TestADateColumnIsNotReadPast:
    def test_a_column_of_dates_under_a_strange_heading_is_offered(self):
        rows = [
            ["Txn Dt", "Narrative", "Amount"],
            [date(2025, 4, 1), "Customer payment", 1000],
            [date(2025, 4, 2), "Customer payment", 2000],
            [date(2025, 4, 3), "Owner transfer", 5000],
        ]
        binding = parse_rows(rows, BANK).mapping.by_field()["transaction_date"]
        assert binding.resolution is Resolution.AMBIGUOUS
        assert [c.header for c in binding.candidates] == ["Txn Dt"]
        assert "holds dates" in binding.note


class TestWhatTheChecksSay:
    def _ctx(self):
        lines = [
            bank_line(transaction_date=None, description=text, deposit_amount=D(amount), running_balance=None)
            for text, amount in (("Tax refund", "88695.65"), ("Owner transfer", "50000"))
        ]
        return case(statement=bank(lines, missing=("transaction_date", "running_balance")))

    def _outcomes(self, ctx):
        return {
            e.rule.spec.code: e.outcome
            for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code.startswith("BNK")])
        }

    def test_a_missing_date_column_is_not_a_warning_about_every_line(self):
        outcome = self._outcomes(self._ctx())["BNK-CMP-001"]
        assert outcome.status is RuleStatus.PASSED
        assert "no date column" in outcome.summary

    def test_the_checks_that_need_a_date_decline_and_say_so(self):
        outcomes = self._outcomes(self._ctx())
        for code in ("BNK-PER-001", "BNK-DUP-001", "BNK-GAP-001"):
            assert outcomes[code].status is RuleStatus.NOT_RUN, code
            assert "date" in outcomes[code].skipped_reason, code

    def test_a_statement_with_dates_still_counts_a_line_missing_one(self):
        lines = [bank_line(), bank_line(row_number=3, transaction_date=None)]
        outcome = self._outcomes(case(statement=bank(lines)))["BNK-CMP-001"]
        assert outcome.status is RuleStatus.WARNING


@pytest.mark.anyio
async def test_the_listing_reaches_the_case_as_a_statement(client, case_id):
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.investigation.enums import DatasetKind, ParseStatus
    from app.investigation.models import Dataset

    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "BANK_STATEMENT"},
        files=[
            (
                "files",
                (
                    "deposits.xlsx",
                    _book(LISTING),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )
        ],
    )
    assert response.status_code == 201, response.text
    swept = (
        await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    ).json()
    for sheet in swept["needs_attention"]:
        named = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "BANK_STATEMENT", "override_reason": "The bank's deposits, as sent."},
        )
        assert named.status_code == 200, named.text

    async with SessionLocal() as session:
        dataset = await session.scalar(
            select(Dataset).where(Dataset.kind == DatasetKind.BANK_STATEMENT, Dataset.is_current.is_(True))
        )
    assert dataset is not None
    assert dataset.parse_status is not ParseStatus.FAILED, dataset.parse_error
    assert dataset.row_count == 4
    assert dataset.total_amount == D("1553913.04")
