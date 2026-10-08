"""A column holds one figure, whoever binds it.

The mapping screen offers every column for every open field, including columns
the mapper has already bound, and says why: the mapper is occasionally wrong and
the auditor has to be able to overrule it, so choosing a bound column takes it
away from the field holding it. The backend never took it away. The set of
columns already spoken for was computed and never consulted, so overruling the
mapper bound one column to two fields - the net and the gross read from the
same figure - and called the layout complete.

A complete layout is remembered against its header row and applied, silently
and at full confidence, to every later file with the same headings: every
client on that accounting system. So a contradictory answer is not a local
mistake. It is the next file's mapping.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.mapper import Resolution, apply_confirmation, as_profile, map_headers
from app.ingest.profiles import _valid_bindings
from app.investigation.models import MappingProfile

SALES = DocumentKind.SALES_REGISTER

#: A register whose pre-VAT total is headed "Total" and whose gross is "Amount
#: Due". The mapper reads "Total" as the gross, which is the usual meaning and
#: wrong here - exactly the case the auditor is offered bound columns for.
HEADERS = ["Invoice No", "Invoice Date", "Customer", "Total", "VAT", "Amount Due"]


class TestOverrulingTheMapper:
    def test_the_column_moves_to_the_field_the_auditor_gave_it_to(self):
        mapping = map_headers(HEADERS, SALES)
        assert mapping.by_field()["gross_amount"].column_index == 3, "premise: the mapper read it as gross"

        settled = apply_confirmation(mapping, {"net_consideration": 3})
        fields = settled.by_field()

        assert fields["net_consideration"].resolution is Resolution.CONFIRMED
        assert fields["net_consideration"].column_index == 3
        assert "took it from gross amount" in fields["net_consideration"].note

    def test_the_field_it_was_taken_from_is_asked_about_rather_than_left_reading_it(self):
        settled = apply_confirmation(map_headers(HEADERS, SALES), {"net_consideration": 3})
        gross = settled.by_field()["gross_amount"]

        assert gross.resolution is Resolution.AMBIGUOUS
        assert gross.column_index is None
        assert "'Total' was read as gross amount until it was given to net consideration" in gross.note
        assert [b.column_index for b in settled.bindings if b.bound].count(3) == 1
        assert not settled.complete, "a field with no column is still a question"

    def test_answering_that_field_too_settles_the_layout(self):
        first = apply_confirmation(map_headers(HEADERS, SALES), {"net_consideration": 3})
        settled = apply_confirmation(first, {"gross_amount": 5})

        assert settled.complete
        assert as_profile(settled)["net_consideration"] == 3
        assert as_profile(settled)["gross_amount"] == 5


class TestOneColumnForTwoFields:
    def test_neither_field_is_settled(self):
        mapping = map_headers(["Invoice No", "Invoice Date", "Value", "Sum", "VAT", "Total"], SALES)
        settled = apply_confirmation(mapping, {"net_consideration": 2, "gross_amount": 2})
        fields = settled.by_field()

        for name, other in (("net_consideration", "gross amount"), ("gross_amount", "net consideration")):
            assert fields[name].resolution is Resolution.AMBIGUOUS
            assert fields[name].column_index is None
            assert f"for {other}" in fields[name].note
        assert not settled.complete
        assert "net_consideration" not in as_profile(settled)
        assert "gross_amount" not in as_profile(settled)

    def test_a_field_holding_the_contested_column_keeps_it(self):
        """A column changes hands only on an answer that settles it."""
        mapping = map_headers(HEADERS, SALES)
        settled = apply_confirmation(mapping, {"net_consideration": 3, "output_vat": 3})

        assert settled.by_field()["gross_amount"].column_index == 3
        assert settled.by_field()["net_consideration"].resolution is Resolution.AMBIGUOUS
        assert settled.by_field()["output_vat"].resolution is Resolution.AMBIGUOUS

    def test_an_answer_about_a_field_the_sheet_lacks_takes_nothing(self):
        mapping = map_headers(HEADERS, SALES)
        settled = apply_confirmation(mapping, {"no_such_field": 3})
        assert settled.by_field()["gross_amount"].column_index == 3

    def test_saying_a_field_is_absent_clashes_with_nothing(self):
        mapping = map_headers(HEADERS, SALES)
        settled = apply_confirmation(mapping, {"net_consideration": None})
        assert settled.by_field()["gross_amount"].column_index == 3
        assert settled.by_field()["net_consideration"].resolution is Resolution.UNRESOLVED


class TestAProfileStoredBeforeThis:
    def test_a_column_it_gives_to_two_fields_goes_back_to_the_mapper(self):
        """A profile recorded from a contradictory answer is not a layout.

        Applied, it would read one figure twice on every later file with the
        same headings. The fields sharing the column are dropped from it; the
        rest of the profile still applies.
        """
        profile = MappingProfile(bindings={"account_name": 1, "opening_debit": 3, "closing_debit": 3})
        assert _valid_bindings(profile, width=8) == {"account_name": 1}

    def test_the_mapper_then_reads_those_fields_from_the_headings(self):
        profile = {"invoice_number": 0, "net_consideration": 3, "gross_amount": 3}
        mapping = map_headers(HEADERS, SALES, profile=_valid_bindings(MappingProfile(bindings=profile), 6))
        assert mapping.by_field()["invoice_number"].resolution is Resolution.PROFILE
        assert [b.column_index for b in mapping.bindings if b.bound].count(3) == 1


# ------------------------------------------------------------------- end to end
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _book(rows: list[list]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Sheet1")
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


ROWS = [
    HEADERS,
    ["SI-0001", "2025-01-15", "Customer A", "1000.00", "150.00", "1150.00"],
    ["SI-0002", "2025-02-11", "Customer B", "2000.00", "300.00", "2300.00"],
]


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _open_sheet(client, case_id) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "SALES_REGISTER"},
        files=[("files", ("register.xlsx", _book(ROWS), XLSX))],
    )
    assert response.status_code == 201, response.text
    response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert response.status_code == 200, response.text
    view = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()
    assert view["sheets"], "the premise: the net column is put to the auditor"
    return view["sheets"][0]


async def _stored(fingerprint: str) -> list[MappingProfile]:
    from sqlalchemy import select

    from app.db import SessionLocal

    async with SessionLocal() as session:
        return list(
            (await session.execute(select(MappingProfile).where(MappingProfile.fingerprint == fingerprint)))
            .scalars()
            .all()
        )


class TestNothingContradictoryIsRemembered:
    async def test_taking_a_bound_column_leaves_the_layout_open_and_unstored(self, client, case_id):
        sheet = await _open_sheet(client, case_id)
        url = f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}"

        response = await client.post(url, json={"choices": {"net_consideration": 3}})
        assert response.status_code == 200, response.text
        settled = response.json()

        assert not settled["complete"]
        assert [b["field"] for b in settled["needs_confirmation"]] == ["gross_amount"]
        assert await _stored(settled["fingerprint"]) == [], "a layout reading one column twice was remembered"

    async def test_once_the_displaced_field_is_answered_the_layout_is_kept(self, client, case_id):
        sheet = await _open_sheet(client, case_id)
        url = f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}"

        await client.post(url, json={"choices": {"net_consideration": 3}})
        response = await client.post(url, json={"choices": {"gross_amount": 5}})
        assert response.status_code == 200, response.text
        settled = response.json()

        assert settled["complete"]
        stored = await _stored(settled["fingerprint"])
        assert len(stored) == 1
        assert stored[0].bindings["net_consideration"] == 3
        assert stored[0].bindings["gross_amount"] == 5
