"""What a trial balance's card says it read.

A trial balance exported at every level of its chart - each group heading on a
row of its own, carrying the sum of the accounts beneath it - with three pairs
of debit and credit columns: opening, movement, closing. The card said "3
accounts", "Debits 2,730,000.00", "Credits 2,730,000.00" and "10 line(s) read
as a total or a note", and an auditor who opened the sheet saw thirteen
accounts and could not tell which debits and credits those were.

Both were the engine reading the file correctly and saying so badly. The ten
lines were the chart's group headings, each set aside only after it was found
to equal the accounts beneath it; the debit and credit were the closing pair,
summed over the three accounts at the lowest level. The card now says which
rows are headings, and names every pair of columns the file carries.
"""

import io

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: Two accounts, each under two group headings, at three pairs of columns. The
#: arithmetic says which pair is which: opening and movement come to closing.
ALL_LEVELS = [
    [None] * 8,
    ["Account Code", "Account Name", "Debit", "Credit", "Debit", "Credit", "Debit", "Credit"],
    [1, "Assets", 1000, None, 500, 200, 1300, None],
    [11, "Current assets", 1000, None, 500, 200, 1300, None],
    [1101, "Bank", 1000, None, 500, 200, 1300, None],
    [2, "Liabilities", None, 1000, 200, 500, None, 1300],
    [21, "Payables", None, 1000, 200, 500, None, 1300],
    [2101, "Supplier A", None, 1000, 200, 500, None, 1300],
]

#: One pair of columns, and no headings.
ONE_PAIR = [
    ["Account Code", "Account Name", "Debit", "Credit"],
    [1101, "Bank", 1300, None],
    [2101, "Supplier A", None, 1000],
    [3101, "Capital", None, 300],
]


def book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


async def _card(client, case_id: str, rows: list[list]) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "TRIAL_BALANCE"},
        files=[("files", ("tb.xlsx", book(rows), XLSX))],
    )
    assert response.status_code == 201, response.text
    summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
    return next(slot for slot in summary["pack"] if slot["document_kind"] == "TRIAL_BALANCE")


@pytest.mark.asyncio
class TestAChartListedAtEveryLevel:
    async def test_the_accounts_are_the_lowest_level(self, client, case_id):
        card = await _card(client, case_id, ALL_LEVELS)

        assert card["status"] == "VALIDATED"
        assert card["invoice_count"] == 2

    async def test_its_group_headings_are_counted_as_headings(self, client, case_id):
        """Not as "a total or a note": they are accounts the file lists, checked."""
        card = await _card(client, case_id, ALL_LEVELS)

        assert card["heading_rows"] == 4
        assert card["skipped_rows"] == 0

    async def test_every_pair_of_columns_is_named(self, client, case_id):
        card = await _card(client, case_id, ALL_LEVELS)

        assert [(tier["label"], tier["debit"], tier["credit"]) for tier in card["ledger_tiers"]] == [
            ("Opening balance", "1000.00", "1000.00"),
            ("Movement in the period", "700.00", "700.00"),
            ("Closing balance", "1300.00", "1300.00"),
        ]

    async def test_the_headings_are_not_added_in(self, client, case_id):
        """Read through the accounts once - not once per level they sit under."""
        card = await _card(client, case_id, ALL_LEVELS)
        closing = next(tier for tier in card["ledger_tiers"] if tier["tier"] == "closing")

        assert closing["debit"] == "1300.00"


@pytest.mark.asyncio
class TestOnePairOfColumns:
    async def test_one_pair_is_shown_as_the_one_it_is(self, client, case_id):
        card = await _card(client, case_id, ONE_PAIR)

        (tier,) = card["ledger_tiers"]
        assert (tier["debit"], tier["credit"]) == ("1300.00", "1300.00")
        assert card["heading_rows"] == 0


@pytest.mark.asyncio
class TestOtherCardsAreUnchanged:
    async def test_a_statement_carries_no_ledger_figures(self, client, case_id):
        rows = [["Amount", "Description"], [1000, "Transfer"], [2000, "Refund"]]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "BANK_STATEMENT"},
            files=[("files", ("deposits.xlsx", book(rows), XLSX))],
        )
        assert response.status_code == 201, response.text
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        card = next(slot for slot in summary["pack"] if slot["document_kind"] == "BANK_STATEMENT")

        assert card["ledger_tiers"] == []
        assert card["heading_rows"] == 0
