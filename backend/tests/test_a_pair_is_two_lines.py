"""A pair is shown as its two lines, and a count says what it counted.

The validation panel of the near-duplicate check said "6 pair(s) bill the same
amount to the same customer within seven days under different invoice
numbers", then listed six lines of six different amounts. Each was the later
invoice of a pair, with the earlier one reduced to its date among the figures,
so the list contradicted the sentence above it. Every check that groups lines
did the same: a repeated reference pointed at its first row and named the rest
in a string of row numbers, a reversal at its inbound side.

And every count was called rows. A statement check raising one exception per
missing column put "rows examined 6, rows it took issue with 7" on the screen.

Constructed data throughout. Nothing here is any taxpayer's file.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.rules.registry import all_rules, execute

from .conftest import attach
from .spec_fixtures import bank, bank_line, case, row

D = Decimal


def _outcome(ctx, code):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


def _sale(number: str, day: int, *, amount: str = "1000.00", customer: str = "300000000000003"):
    return row(
        number,
        row_id=uuid.uuid4(),
        row_number=day,
        invoice_date=date(2025, 1, 1) + timedelta(days=day),
        counterparty_tax_id=customer,
        amount_excl_vat=D(amount),
        vat_charged=(D(amount) * D("0.15")).quantize(D("0.01")),
    )


# ------------------------------------------------------------- what is recorded
class TestAPairNamesBothOfItsLines:
    def test_the_later_invoice_carries_the_earlier_one(self):
        earlier, later = _sale("INV-1", 3), _sale("INV-2", 7)
        outcome = _outcome(case(sales=[earlier, later]), "SR-NDP-001")

        (pair,) = outcome.exceptions
        assert pair.row_id == later.row_id
        assert pair.with_rows == (earlier.row_id,)
        assert outcome.unit == "pair"
        assert "Each pair is listed as its two invoices" in outcome.summary

    def test_an_invoice_between_two_others_is_in_both_pairs(self):
        """Three invoices of one amount a few days apart are two pairs, sharing the middle one."""
        first, middle, last = _sale("A", 2), _sale("B", 6), _sale("C", 10)
        outcome = _outcome(case(sales=[first, middle, last]), "SR-NDP-001")

        pairs = {(e.with_rows, e.row_id) for e in outcome.exceptions}
        assert pairs == {((first.row_id,), middle.row_id), ((middle.row_id,), last.row_id)}

    def test_lines_that_are_not_a_pair_are_not_listed_together(self):
        apart = [_sale("A", 2), _sale("B", 2, amount="2000.00"), _sale("C", 20)]
        outcome = _outcome(case(sales=apart), "SR-NDP-001")
        assert outcome.exceptions == []


class TestAGroupNamesEveryLineInIt:
    def test_a_repeated_reference_carries_every_row_with_it(self):
        rows = [
            _sale("INV-9", 3, amount="1000.00"),
            _sale("INV-9", 4, amount="2500.00"),
            _sale("INV-9", 5, amount="4000.00"),
        ]
        outcome = _outcome(case(sales=rows), "SR-DUP-001")

        (repeated,) = outcome.exceptions
        assert repeated.row_id == rows[0].row_id
        assert repeated.with_rows == (rows[1].row_id, rows[2].row_id)
        assert outcome.unit == "reference"

    def test_a_bank_line_repeated_carries_its_twin(self):
        lines = [
            bank_line(row_id=uuid.uuid4(), row_number=2, counterparty_ref="REF-1"),
            bank_line(row_id=uuid.uuid4(), row_number=3, counterparty_ref="REF-1"),
        ]
        outcome = _outcome(case(statement=bank(lines)), "BNK-DUP-001")

        (repeated,) = outcome.exceptions
        assert {repeated.row_id, *repeated.with_rows} == {line.row_id for line in lines}
        assert outcome.unit == "transaction"

    def test_a_reversal_carries_the_movement_that_reversed_it(self):
        paid_in = bank_line(row_id=uuid.uuid4(), row_number=2, deposit_amount=D("5000.00"))
        paid_out = bank_line(
            row_id=uuid.uuid4(),
            row_number=3,
            transaction_date=date(2025, 1, 21),
            deposit_amount=None,
            withdrawal_amount=D("5000.00"),
        )
        outcome = _outcome(case(statement=bank([paid_in, paid_out])), "BNK-REV-001")

        (reversal,) = outcome.exceptions
        assert reversal.row_id == paid_in.row_id
        assert reversal.with_rows == (paid_out.row_id,)
        assert outcome.unit == "pair"


class TestACountSaysWhatItCounted:
    def test_missing_columns_are_counted_as_columns(self):
        statement = bank(
            [bank_line(row_number=n) for n in range(2, 8)],
            missing=("closing_balance", "counterparty_ref", "direction"),
        )
        outcome = _outcome(case(statement=statement), "BNK-STR-001")

        assert outcome.records_evaluated == 6
        assert outcome.records_affected == 3
        assert outcome.unit == "column"

    def test_a_missing_column_is_described_in_words(self):
        """Case 8 showed "FIELD closing_balance, STATE ABSENT" under each one."""
        statement = bank([bank_line()], missing=("closing_balance",))
        [record] = _outcome(case(statement=statement), "BNK-STR-001").exceptions

        assert record.computed["field"] == "closing balance"
        assert record.computed["state"] == "Absent from the file"

    def test_a_check_that_groups_lines_never_calls_them_rows(self):
        """Over every check: one whose exceptions name other lines says what it counts."""
        rows = [_sale("INV-1", 3), _sale("INV-2", 7), _sale("INV-2", 8, amount="3000.00")]
        lines = [
            bank_line(row_id=uuid.uuid4(), row_number=2, counterparty_ref="REF-1"),
            bank_line(row_id=uuid.uuid4(), row_number=3, counterparty_ref="REF-1"),
        ]
        executed = execute(case(sales=rows, statement=bank(lines)))
        grouping = [e for e in executed if any(x.with_rows for x in e.outcome.exceptions)]

        assert grouping, "the case is built to raise a pair and a repeated reference"
        for item in grouping:
            assert item.outcome.unit != "row", f"{item.rule.spec.code} groups lines and calls them rows"


# --------------------------------------------------------- what the screen gets
def _sales_register() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Sales"
    sheet.append(
        [
            "Invoice Number",
            "Invoice Date",
            "Customer Name",
            "Customer VAT Number",
            "Description",
            "Amount Excl VAT",
            "VAT Amount",
            "Total Incl VAT",
        ]
    )
    sheet.append(["S-100", date(2025, 2, 3), "Customer 21", "300000000000011", "Bags", 139.13, 20.87, 160.00])
    sheet.append(["S-101", date(2025, 2, 7), "Customer 21", "300000000000011", "Bags", 139.13, 20.87, 160.00])
    sheet.append(
        ["S-102", date(2025, 2, 20), "Customer 18", "300000000000029", "Boxes", 5543.48, 831.52, 6375.00]
    )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.anyio
class TestTheScreenIsGivenBothLines:
    async def _round(self, client, case_id) -> None:
        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", _sales_register())
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

    async def test_a_pair_comes_back_as_its_two_invoices(self, client, case_id):
        await self._round(client, case_id)
        response = await client.get(f"/api/cases/{case_id}/investigation/validation/SR-NDP-001/exceptions")
        assert response.status_code == 200, response.text

        (pair,) = response.json()
        invoices = [
            next(field["value"] for field in line["fields"] if field["key"] == "invoice_number")
            for line in [pair["line"], *pair["with_lines"]]
        ]
        assert sorted(invoices) == ["S-100", "S-101"]

    async def test_the_check_says_it_counted_pairs(self, client, case_id):
        await self._round(client, case_id)
        response = await client.get(f"/api/cases/{case_id}/investigation/validation")
        assert response.status_code == 200, response.text
        results = {r["rule_code"]: r for s in response.json()["sections"] for r in s["results"]}

        assert results["SR-NDP-001"]["unit"] == "pair"
        assert results["SR-NDP-001"]["records_affected"] == 1
