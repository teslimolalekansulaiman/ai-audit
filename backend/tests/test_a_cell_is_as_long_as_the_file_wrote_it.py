"""A cell is as long as the file wrote it.

The first reverse-charge listing to reach the platform wrote its treatment as
"Imports subject to VAT accounted for through reverse charge mechanism (15%)":
seventy-seven characters, into a column that held sixty-four. The insert failed,
the transaction rolled back, and confirming the workbook's sheets returned an
error in place of every sheet on it.

Every column a parsed file writes into had a length chosen for the values
somebody imagined, and each was the same crash waiting for the file that ran
past it. These tests upload files whose cells are longer than any of those
lengths, through the real ingestion path and in both scripts the files arrive
in, and read back what was stored. A cut value would be a value the taxpayer
never wrote, so what is read back is compared for equality, not presence.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from sqlalchemy import select

from app.db import Base, SessionLocal
from app.investigation.models import (
    BankLine,
    CaseAccountRole,
    CustomsDeclarationLine,
    Dataset,
    LedgerAccount,
    RegisterRow,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The treatment exactly as the listing that exposed this wrote it.
LABEL = "Imports subject to VAT accounted for through reverse charge mechanism (15%)"

#: Longer than any length a column on the parsing path ever had - the widest was
#: 512 - and in both scripts, because a limit counted in characters and a file
#: written in Arabic are not the same arithmetic as a file written in English.
ARABIC = "توريد وتركيب أعمال الكهرباء والميكانيكا للمرحلة الثانية من المشروع"
LATIN = "supply and installation of electrical and mechanical works, phase two"
LONG = " - ".join([ARABIC, LATIN] * 4)

#: A tax-identifier cell naming several registrations, as an export can.
SEVERAL_REGISTRATIONS = "300000000000003 / 300000000000004 / 300000000000005"


def _book(sheets: dict[str, list[list]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _upload(client, case_id: str, kind: str, data: bytes) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (f"{kind.lower()}.xlsx", data, XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"], response.json()["rejected"]


async def _settle_columns(client, case_id: str) -> None:
    """Any column question answered "not in this file", as an auditor would for
    a field the file does not carry."""
    work = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()
    for sheet in work["sheets"]:
        if sheet["complete"]:
            continue
        choices = {binding["field"]: None for binding in sheet["needs_confirmation"]}
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": choices},
        )
        assert response.status_code == 200, response.text


async def _stored(model, case_id: str) -> list:
    """The rows of the current version of the one dataset this model was read into.

    The current version only: answering a column question rebuilds the dataset,
    and the version before it is kept, because a round already run is pinned to
    the rows it read.
    """
    async with SessionLocal() as session:
        current = (
            await session.execute(
                select(Dataset.id)
                .where(Dataset.case_id == uuid.UUID(case_id), Dataset.id.in_(select(model.dataset_id)))
                .order_by(Dataset.version.desc())
                .limit(1)
            )
        ).scalar_one()
        return list((await session.execute(select(model).where(model.dataset_id == current))).scalars())


class TestTheListingThatTookTheUploadDown:
    async def test_its_treatment_is_stored_whole(self, client, case_id):
        """The header row and the treatment exactly as the listing wrote them."""
        headers = [
            "Application Name",
            "TAX Rate Code",
            "Supplier Name",
            "Description of the service",
            "Invoice No.",
            "Invoice Date",
            "Country",
            "VAT Number",
            "Tax Rate",
            "Invoice CCY",
            "Exchange rate",
            "Line Amount (CCY)",
            "VAT (CCY)",
            "Invoice Amount (CCY)",
            "Line Amount (SAR)",
            "VAT (SAR)",
            "Invoice Amount (SAR)",
        ]
        line = [
            "Payable",
            LABEL,
            "Overseas Supplier",
            "Report submission charges",
            "HR-1",
            date(2025, 3, 26),
            "UK",
            "GB 000000000",
            0,
            "USD",
            3.75,
            76500,
            0,
            76500,
            286875,
            0,
            286875,
        ]
        await _upload(client, case_id, "REVERSE_CHARGE_PURCHASES", _book({"RCM": [headers, line]}))
        await _settle_columns(client, case_id)

        (row,) = await _stored(RegisterRow, case_id)
        assert row.supply_category == LABEL
        assert len(LABEL) > 64, "the length the column used to have"


class TestEveryTextColumnTakesWhatTheFileWrote:
    async def test_a_purchase_register_and_the_round_over_it(self, client, case_id):
        """Every text column the purchase schema binds, then a round over the
        rows - the values travel on into exceptions and readings, and a crash
        moved downstream is the same crash."""
        headers = [
            "Invoice Number",
            "Invoice Date",
            "Supplier Name",
            "Vendor VAT Number",
            "Description",
            "Tax Treatment",
            "GL Account",
            "UOM",
            "Line Type",
            "Original Invoice Number",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ]
        rows = [
            [
                f"{LONG} / {n}",
                date(2025, 3, n),
                LONG,
                SEVERAL_REGISTRATIONS,
                LONG,
                LONG,
                LONG,
                LONG,
                LONG,
                f"{LONG} / original {n}",
                1000,
                150,
                1150,
            ]
            for n in (1, 2, 3)
        ]
        await _upload(client, case_id, "PURCHASE_REGISTER", _book({"Purchases": [headers, *rows]}))
        await _settle_columns(client, case_id)

        stored = sorted(await _stored(RegisterRow, case_id), key=lambda row: row.row_number)
        assert [row.invoice_number for row in stored] == [f"{LONG} / {n}" for n in (1, 2, 3)]
        for row in stored:
            assert row.counterparty_name == LONG
            assert row.counterparty_tax_id == SEVERAL_REGISTRATIONS
            assert row.supply_category == LONG
            assert row.gl_account == LONG
            assert row.unit_of_measure == LONG
            assert row.line_type == LONG
            assert row.original_invoice_number.startswith(LONG)

        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

    async def test_a_sales_register(self, client, case_id):
        """The one text column the purchase schema does not carry."""
        headers = [
            "Invoice Number",
            "Invoice Date",
            "Customer Name",
            "Customer VAT Number",
            "Description",
            "Payment Status",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ]
        line = ["SI-1", date(2025, 3, 1), LONG, SEVERAL_REGISTRATIONS, LONG, LONG, 1000, 150, 1150]
        await _upload(client, case_id, "SALES_REGISTER", _book({"Sales": [headers, line]}))
        await _settle_columns(client, case_id)

        (row,) = await _stored(RegisterRow, case_id)
        assert row.payment_status == LONG
        assert row.counterparty_name == LONG

    async def test_a_trial_balance_and_the_roles_read_from_it(self, client, case_id):
        """The account's code and name travel into the case's and the
        taxpayer's role records when an auditor settles what it is for."""
        code = "4000-" + "7" * 95
        await _upload(
            client,
            case_id,
            "TRIAL_BALANCE",
            _book(
                {
                    "TB": [
                        ["Account Code", "Account Name", "Account Type", "Debit", "Credit"],
                        [code, LONG, LONG, 0, 1000],
                    ]
                }
            ),
        )
        await _settle_columns(client, case_id)

        (account,) = await _stored(LedgerAccount, case_id)
        assert (account.gl_account_code, account.account_name, account.account_type) == (code, LONG, LONG)

        roles = f"/api/cases/{case_id}/investigation/documents/account-roles"
        assert (await client.get(roles)).status_code == 200
        response = await client.post(roles, json={"choices": {code: "REVENUE_TRADING"}})
        assert response.status_code == 200, response.text
        async with SessionLocal() as session:
            settled = (
                await session.execute(
                    select(CaseAccountRole).where(CaseAccountRole.case_id == uuid.UUID(case_id))
                )
            ).scalar_one()
        assert (settled.account_code, settled.account_name) == (code, LONG)

    async def test_a_customs_register(self, client, case_id):
        headers = [
            "Declaration Number",
            "Provisional Number",
            "Declaration Date",
            "Hijri Date",
            "Importer Name",
            "Importer VAT Number",
            "Country of Origin",
            "Country of Destination",
            "Item Description",
            "HS Code",
            "Invoice Currency",
            "Customs Value",
            "Customs Duty",
            "Import VAT",
        ]
        line = [
            f"{LONG} / 1",
            f"{LONG} / provisional",
            date(2025, 3, 1),
            f"1446-09-01 {ARABIC}",
            LONG,
            SEVERAL_REGISTRATIONS,
            LONG,
            LONG,
            LONG,
            "8504.40.90 / " * 10,
            "US dollar, converted at the rate customs applied on the day of clearance",
            10000,
            500,
            1575,
        ]
        await _upload(client, case_id, "CUSTOMS_IMPORT", _book({"Imports": [headers, line]}))
        await _settle_columns(client, case_id)

        (row,) = await _stored(CustomsDeclarationLine, case_id)
        assert row.declaration_number == f"{LONG} / 1"
        assert row.provisional_number == f"{LONG} / provisional"
        assert row.hijri_date == f"1446-09-01 {ARABIC}"
        assert (row.trader_name, row.origin_country, row.destination_country) == (LONG, LONG, LONG)
        assert row.trader_vatin == SEVERAL_REGISTRATIONS
        assert row.hs_code == ("8504.40.90 / " * 10).strip()
        assert row.invoice_currency.startswith("US dollar, converted")

    async def test_a_bank_statement(self, client, case_id):
        headers = ["Date", "Description", "Counterparty", "Deposit", "Withdrawal", "Balance"]
        line = [date(2025, 3, 1), LONG, LONG, 1000, None, 1000]
        await _upload(client, case_id, "BANK_STATEMENT", _book({"Bank": [headers, line]}))
        await _settle_columns(client, case_id)

        (row,) = await _stored(BankLine, case_id)
        assert row.counterparty_ref == LONG


class TestOnePopulationFromManySheets:
    async def test_a_year_of_monthly_tabs(self, client, case_id):
        """Twelve tabs of the longest name a workbook allows, read into one
        population whose record names every one of them."""
        names = [f"Purchase register month {month:02d} 2025" for month in range(1, 13)]
        headers = [
            "Invoice No.",
            "Invoice Date",
            "Supplier Name",
            "Amount Excl. VAT",
            "VAT Amount",
            "Total Incl. VAT",
        ]
        book = {
            name: [headers, [f"PI-{month}", date(2025, month, 1), "Supplier", 1000, 150, 1150]]
            for month, name in enumerate(names, 1)
        }
        await _upload(client, case_id, "PURCHASE_REGISTER", _book(book))

        async with SessionLocal() as session:
            dataset = (
                await session.execute(
                    select(Dataset).where(
                        Dataset.case_id == uuid.UUID(case_id), Dataset.kind == "PURCHASE_REGISTER"
                    )
                )
            ).scalar_one()
        assert all(name in dataset.sheet_name for name in names)
        assert len(dataset.sheet_name) > 255, "the length the column used to have"


class TestTheMigrationAndTheModelsAgree:
    """The migration names every column it widens; the models must say the same."""

    @staticmethod
    def _migration():
        path = (
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "0096_a_cell_is_as_long_as_the_file_wrote_it.py"
        )
        spec = importlib.util.spec_from_file_location("widening", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_every_widened_column_has_no_length_in_the_model(self):
        for table, column, _was in self._migration()._WIDENED:
            declared = Base.metadata.tables[table].c[column].type
            assert getattr(declared, "length", None) is None, f"{table}.{column}"

    def test_no_dropped_index_is_declared_again(self):
        for _name, table, column in self._migration()._UNREAD_INDEXES:
            indexed = {c.name for index in Base.metadata.tables[table].indexes for c in index.columns}
            assert column not in indexed, f"{table}.{column}"
