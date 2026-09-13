"""The registers behind the pack, end to end over HTTP.

The same route the VAT return takes: a slot on the pack that is there before
anything is attached, a workbook dropped on it, a parsed dataset behind it, and
a section of the validation screen reporting what the checks made of it - once
for the goods that came in and once for the goods that went out.

What is tested here is the part that only shows up whole: that a file which
differs from the declared structure says so on the pack card and again in the
validation, rather than being read as though it matched, and that the two
directions stay separate populations all the way through.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A declaration register as one system publishes it: Arabic headers, no VAT
#: column, and a reference column of its own that the schema has no field for.
ARABIC_HEADERS = [
    "اسم المستورد/المصدر",
    "الرقم المبدئي",
    "رقم البيان",
    "دولة المقصد",
    "وصف الصنف في الفاتورة",
    "الوزن القائم",
    "الوزن الصافي",
    "القيمة بالريال",
    "مرجع المخلص",
]
ARABIC_ROWS = [
    ["AAA", 300, 500, "السعودية", "ضاغط هواء", 1300, 1280, 4, "BRK-1"],
    ["AAA", 301, 501, "السعودية", "الة صنع أكياس", 1300, 1300, 38367, "BRK-2"],
    ["AAA", 302, 502, "السعودية", "الة لحام سفلي", 1600, 1600, 195671, "BRK-3"],
]


def _workbook(name: str, header: list, rows: list[list]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def _attach(client, case_id, data: bytes, kind: str = "CUSTOMS_IMPORT") -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", ("imports.xlsx", data, XLSX))],
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"], response.json()["rejected"]
    return response.json()


async def _summary(client, case_id) -> dict:
    return (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()


def _slot(body: dict, kind: str = "CUSTOMS_IMPORT") -> dict:
    return next(slot for slot in body["pack"] if slot["document_kind"] == kind)


@pytest.fixture
def imports_workbook() -> bytes:
    return _workbook("IMPORT ZATCA", ARABIC_HEADERS, ARABIC_ROWS)


class TestTheSlotIsThereBeforeAnythingIsAttached:
    @pytest.mark.parametrize("kind", ["CUSTOMS_IMPORT", "CUSTOMS_EXPORT"])
    async def test_an_empty_case_offers_somewhere_to_put_them(self, client, case_id, kind):
        body = await _summary(client, case_id)
        slot = _slot(body, kind)
        assert slot["status"] == "NOT_UPLOADED"
        assert slot["pinned"], "a slot nobody can see is a slot nobody uses"

    async def test_it_sits_with_the_pack_and_not_among_the_core_three(self, client, case_id):
        """A return still reconciles against the two registers without it, so
        the readiness message must not start counting it against the core."""
        body = await _summary(client, case_id)
        assert _slot(body)["core"] is False
        assert "0 of the 3" in body["readiness"]["message"] or not body["readiness"]["present"]


class TestWhatTheSlotReportsOnceFilled:
    async def test_the_declarations_are_parsed_and_totalled(
        self, client, case_id, imports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        slot = _slot(await _summary(client, case_id))
        assert slot["status"] == "VALIDATED"
        assert slot["invoice_count"] == 3
        assert slot["total_amount"] == "234042.00"

    async def test_a_column_the_schema_expected_and_the_file_omits_is_reported(
        self, client, case_id, imports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        slot = _slot(await _summary(client, case_id))
        assert "import_vat" in slot["missing_fields"]

    async def test_a_column_the_file_carries_and_nothing_reads_is_reported(
        self, client, case_id, imports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        slot = _slot(await _summary(client, case_id))
        assert slot["unmapped_columns"] == ["مرجع المخلص"]

    async def test_a_file_that_matches_the_schema_reports_neither(self, client, case_id):
        await _attach(
            client,
            case_id,
            _workbook(
                "Imports",
                [
                    "Declaration No",
                    "Provisional No",
                    "Import Date",
                    "Hijri Date",
                    "Importer",
                    "Importer VAT Number",
                    "Country of Origin",
                    "Country of Destination",
                    "Goods Description",
                    "HS Code",
                    "Invoice Quantity",
                    "Invoice Currency",
                    "Gross Weight",
                    "Net Weight",
                    "Customs Value",
                    "Duty",
                    "Import VAT",
                ],
                [
                    [
                        "BAY-1", 300, "2025-02-03", "1446/08/04", "Widgets Co", "300000000000003",
                        "DE", "SA", "Machine", "8477.10", 25, "SAR", 1300, 1280, 100000, 0, 15000,
                    ]
                ],
            ),
        )
        slot = _slot(await _summary(client, case_id))
        assert slot["missing_fields"] == []
        assert slot["unmapped_columns"] == []


class TestTheValidationScreen:
    async def test_the_import_checks_report_under_their_own_heading(
        self, client, case_id, imports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        created = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert created.status_code == 201, created.text

        body = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        section = next(s for s in body["sections"] if s["key"] == "imports")
        assert section["records_analysed"] == 3
        codes = {result["rule_code"] for result in section["results"]}
        assert {"IMP-STR-001", "IMP-DUP-001", "IMP-VAT-001", "IMP-WGT-001"} <= codes

    async def test_the_structural_difference_is_carried_into_the_validation(
        self, client, case_id, imports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})

        body = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        section = next(s for s in body["sections"] if s["key"] == "imports")
        structure = next(r for r in section["results"] if r["rule_code"] == "IMP-STR-001")
        assert structure["status"] == "WARNING"
        assert "import vat" in structure["summary"]
        assert "مرجع المخلص" in structure["summary"]

    async def test_the_vat_check_declines_rather_than_passing_on_an_absent_column(
        self, client, case_id, imports_workbook
    ):
        """The whole point: a register with no VAT column has not shown that no
        VAT was paid, and a green tick here would say exactly that."""
        await _attach(client, case_id, imports_workbook)
        await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})

        body = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        section = next(s for s in body["sections"] if s["key"] == "imports")
        vat = next(r for r in section["results"] if r["rule_code"] == "IMP-VAT-001")
        assert vat["status"] == "NOT_RUN"
        assert vat["skipped_reason"]


#: An export register as the customs system publishes it. The same declaration
#: as an import, both of its dates, and nothing charged on it.
EXPORT_HEADERS = [
    "اسم المستورد/المصدر",
    "الرقم المبدئي",
    "رقم البيان",
    "تاريخ البيان - هجري",
    "تاريخ البيان",
    "وصف الصنف في الفاتورة",
    "كمية الفاتورة",
    "عملة الفاتورة",
    "الوزن القائم",
    "الوزن الصافي",
    "القيمة بالريال",
]
EXPORT_ROWS = [
    ["AAA", 1, 100, "1447/07/07", "27/12/25", "حبيبات بولي ايثلين", 25, "ريال سعودي", 25886, 25486, 62817],
    ["AAA", 2, 101, "1447/04/22", "14/10/25", "حبيبات بولي ايثلين", 20, "ريال سعودي", 25500, 25000, 80000],
    ["AAA", 3, 102, "1447/07/07", "27/12/25", "حبيبات بولي بروبلين", 26, "ريال سعودي", 26125, 26125, 111684],
]


@pytest.fixture
def exports_workbook() -> bytes:
    return _workbook("EXPORT ZATCA", EXPORT_HEADERS, EXPORT_ROWS)


class TestTheExportSlot:
    async def test_the_declarations_are_parsed_and_totalled(self, client, case_id, exports_workbook):
        await _attach(client, case_id, exports_workbook, "CUSTOMS_EXPORT")
        slot = _slot(await _summary(client, case_id), "CUSTOMS_EXPORT")
        assert slot["status"] == "VALIDATED"
        assert slot["invoice_count"] == 3
        assert slot["total_amount"] == "254501.00"
        assert slot["period_from"] == "2025-10-14"
        assert slot["period_to"] == "2025-12-27"

    async def test_what_this_export_does_not_carry_is_reported(self, client, case_id, exports_workbook):
        await _attach(client, case_id, exports_workbook, "CUSTOMS_EXPORT")
        slot = _slot(await _summary(client, case_id), "CUSTOMS_EXPORT")
        assert "hs_code" in slot["missing_fields"]
        # Nothing is charged on the way out, so neither is declared and neither
        # is reported absent from every export file ever produced.
        assert "import_vat" not in slot["missing_fields"]
        assert "customs_duty" not in slot["missing_fields"]

    async def test_the_export_checks_report_under_their_own_heading(
        self, client, case_id, exports_workbook
    ):
        await _attach(client, case_id, exports_workbook, "CUSTOMS_EXPORT")
        created = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert created.status_code == 201, created.text

        body = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        section = next(s for s in body["sections"] if s["key"] == "exports")
        assert section["records_analysed"] == 3
        codes = {result["rule_code"] for result in section["results"]}
        assert {"EXP-STR-001", "EXP-DUP-001", "EXP-WGT-001"} <= codes
        assert not any(code.startswith("IMP-") for code in codes)

    async def test_both_directions_can_sit_on_one_case_without_mixing(
        self, client, case_id, imports_workbook, exports_workbook
    ):
        await _attach(client, case_id, imports_workbook)
        await _attach(client, case_id, exports_workbook, "CUSTOMS_EXPORT")
        body = await _summary(client, case_id)
        assert _slot(body, "CUSTOMS_IMPORT")["total_amount"] == "234042.00"
        assert _slot(body, "CUSTOMS_EXPORT")["total_amount"] == "254501.00"


#: A trial balance as the accounting system exports it: the group row, the
#: debit/credit row beneath it, a spacer and a currency column with no heading,
#: and a footer counting the records and totalling every column.
TRIAL_BALANCE_ROWS = [
    [None, None, None, None, "01.10.2025 31.12.2025", None, None, None, None, None],
    ["الرقم", "الاسم", None, None, "الرصيد الافتتاحي", None, "الحركة", None, "الرصيد النهائي", None],
    [None, None, None, None, "مدين", "دائن", "مدين", "دائن", "مدين", "دائن"],
    ["1111010001", "ص ل و", None, "SAR", 0, 0, 450652, 450652, 0, 0],
    ["1112010001", "بنك 1 ريال", None, "SAR", 65586.29, 0, 441660.10, 507246.39, 100, 0],
    ["1120200001", "ينم", None, "SAR", 21381.05, 0, 33617.50, 54998.55, 50, 0],
    ["السجلات", 120, "حساب العملة", "SAR", 86967.34, 0, 925929.60, 1012896.94, 150, 0],
]


def _sheet(name: str, rows: list[list]) -> bytes:
    """A workbook of rows exactly as given, headers and all."""
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def trial_balance_workbook() -> bytes:
    return _sheet("ميزان المراجعة", TRIAL_BALANCE_ROWS)


class TestTheTrialBalanceSlot:
    async def test_the_slot_is_there_before_anything_is_attached(self, client, case_id):
        slot = _slot(await _summary(client, case_id), "TRIAL_BALANCE")
        assert slot["status"] == "NOT_UPLOADED"
        assert slot["pinned"]

    async def test_the_accounts_are_read_and_the_footer_is_not_one_of_them(
        self, client, case_id, trial_balance_workbook
    ):
        await _attach(client, case_id, trial_balance_workbook, "TRIAL_BALANCE")
        slot = _slot(await _summary(client, case_id), "TRIAL_BALANCE")
        assert slot["status"] == "VALIDATED"
        assert slot["invoice_count"] == 3, "the line counting the records was read as an account"
        assert slot["skipped_rows"] == 1

    async def test_the_grouped_columns_reach_the_rules_in_the_right_period(
        self, client, case_id, trial_balance_workbook
    ):
        """Opening, movement and closing are three different questions, and the
        checks that ask them read three different pairs of columns."""
        await _attach(client, case_id, trial_balance_workbook, "TRIAL_BALANCE")
        created = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert created.status_code == 201, created.text

        body = (await client.get(f"/api/cases/{case_id}/investigation/exceptions?phase=1")).json()
        coverage = next(
            entry for entry in body["coverage"] if entry["document"] == "TRIAL_BALANCE"
        )
        states = {field["name"]: field["state"] for field in coverage["fields"]}
        assert states["opening_debit"] == "COMPLETE"
        assert states["period_debit"] == "COMPLETE"
        assert states["closing_debit"] == "COMPLETE"
        assert coverage["extra_columns"] == []


#: A return as a preparer's own system writes it: the ZATCA numbering, and one
#: line of that system's own that the box vocabulary has no name for.
RETURN_ROWS = [
    ["إقرار ضريبة القيمة المضافة", None, None, None],
    ["Line", "Description", "Amount", "VAT"],
    ["1", "Standard rate sales %15", 1565217.40, 234782.61],
    ["3", "Zero rated sales", 0, None],
    ["6", "Total sales", 1565217.40, 234782.61],
    ["7", "Standard rate Domestic Purchase %15", 3024997.04, 453749.56],
    ["12", "Total purchases", 3024997.04, 453749.56],
    [None, "Widget levy recovered from agents", 12000.00, 1800.00],
]


class TestTheReturnSlotSaysWhatItCouldNotRead:
    """A return carries no column mapping, so nothing sends the auditor to a
    screen to settle it. What the card says is the whole of what they get.
    """

    async def test_a_line_no_box_claimed_is_named_on_the_card(self, client, case_id):
        """Its figure is in no box, so it is in no reconciliation either - and
        the difference is then reported as the taxpayer's."""
        await _attach(client, case_id, _sheet("Return", RETURN_ROWS), kind="VAT_RETURN")
        slot = _slot(await _summary(client, case_id), "VAT_RETURN")
        assert slot["parse_status"] == "PARSED", slot["parse_error"]
        assert "Widget levy recovered from agents" in slot["unmapped_columns"]

    async def test_a_sheet_that_is_not_a_return_says_which_sheet_and_what_was_on_it(
        self, client, case_id
    ):
        """The wrong tab of a return workbook and a return the parser cannot
        follow need opposite actions, and the message has to separate them."""
        await _attach(
            client,
            case_id,
            _sheet(
                "Cover",
                [
                    ["Account", "Debit", "Credit"],
                    ["Revenue - trading", 0, 1500000.00],
                    ["Cost of sales", 890000.00, 0],
                ],
            ),
            kind="VAT_RETURN",
        )
        slot = _slot(await _summary(client, case_id), "VAT_RETURN")
        assert slot["parse_status"] == "FAILED"
        assert "Cover" in slot["parse_error"]
        assert "Revenue - trading" in slot["parse_error"]
