"""The import register, end to end over HTTP.

The same route the VAT return takes: a slot on the pack that is there before
anything is attached, a workbook dropped on it, a parsed dataset behind it, and
a section of the validation screen reporting what the checks made of it.

What is tested here is the part that only shows up whole: that a file which
differs from the declared structure says so on the pack card and again in the
validation, rather than being read as though it matched.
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
    async def test_an_empty_case_offers_somewhere_to_put_the_imports(self, client, case_id):
        body = await _summary(client, case_id)
        slot = _slot(body)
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
                    "Importer",
                    "Importer VAT Number",
                    "Country of Origin",
                    "Country of Destination",
                    "Goods Description",
                    "HS Code",
                    "Gross Weight",
                    "Net Weight",
                    "Customs Value",
                    "Duty",
                    "Import VAT",
                ],
                [
                    [
                        "BAY-1", 300, "2025-02-03", "Widgets Co", "300000000000003", "DE", "SA",
                        "Machine", "8477.10", 1300, 1280, 100000, 0, 15000,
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
