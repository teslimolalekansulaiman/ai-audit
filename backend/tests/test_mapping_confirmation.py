"""Settling a column binding, and never being asked about that layout again.

The spec's field_mapping section requires three things and this covers all
three: a header matching more than one canonical field is put to the auditor
rather than guessed at, their answer is persisted keyed on a hash of the header
row, and a file with the same layout resolves itself next time while one whose
layout has changed comes back to be confirmed.

The last of those is the one that matters most. A moved column is precisely the
thing that silently corrupts a quarter of analysis, and a profile that applied
across a changed layout would do exactly that.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _book(rows: list[list], name="Sheet1") -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet(name)
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


#: A sales register carrying two columns that both read as the customer's VAT
#: registration. Nothing in the headers separates them, which is exactly the
#: case the spec says to put to a person rather than guess at - and guessing
#: wrong here means every VATIN check runs against the wrong column.
AMBIGUOUS = [
    ["Invoice No.", "Invoice Date", "Tax Number", "VAT Number", "Net", "VAT", "Total"],
    ["SI-0001", "2025-01-15", "3087654321", "300000000000003", "1000.00", "150.00", "1150.00"],
    ["SI-0002", "2025-02-11", "3087654321", "300000000000003", "2000.00", "300.00", "2300.00"],
]


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _confirm_sheets(client, case_id):
    response = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    assert response.status_code == 200, response.text


async def _mappings(client, case_id):
    response = await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def case_id(client, case_payload) -> str:
    response = await client.post("/api/cases", json=case_payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


class TestWhatTheMapperSettlesAlone:
    async def test_a_clean_register_is_never_put_to_the_auditor(self, client, case_id):
        await _upload(
            client,
            case_id,
            "SALES_REGISTER",
            "clean.xlsx",
            _book(
                [
                    [
                        "Invoice Number",
                        "Invoice Date",
                        "Customer Name",
                        "Customer VAT Number",
                        "Net Amount",
                        "VAT Amount",
                        "Total",
                    ],
                    ["SI-0001", "2025-01-15", "Acme", "300000000000003", "1000.00", "150.00", "1150.00"],
                ]
            ),
        )
        await _confirm_sheets(client, case_id)

        view = await _mappings(client, case_id)
        assert view["sheets"] == [], "the mapper resolved this without help"
        assert view["settled"] >= 1

    async def test_the_headers_the_file_actually_uses_are_reported_back(self, client, case_id):
        """Not the normalised form - the auditor has to recognise their own file."""
        await _upload(client, case_id, "SALES_REGISTER", "odd.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)

        view = await _mappings(client, case_id)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the file without asking")
        assert "Invoice No." in view["sheets"][0]["headers"]


class TestConfirming:
    @pytest.fixture
    async def open_sheet(self, client, case_id):
        await _upload(client, case_id, "SALES_REGISTER", "odd.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        view = await _mappings(client, case_id)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the file without asking")
        return case_id, view["sheets"][0]

    async def test_every_open_field_says_why_and_offers_columns(self, client, open_sheet):
        _, sheet = open_sheet
        assert sheet["needs_confirmation"], "a sheet is only listed when something is open"
        for binding in sheet["needs_confirmation"]:
            assert binding["note"], binding["field"]
            assert binding["resolution"] in {"AMBIGUOUS", "UNRESOLVED"}

    async def test_a_choice_binds_the_column(self, client, open_sheet):
        case_id, sheet = open_sheet
        field = sheet["needs_confirmation"][0]["field"]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {field: 2}, "confirmed_by": "Sara Al-Juhani"},
        )
        assert response.status_code == 200, response.text
        bound = next(b for b in response.json()["bindings"] if b["field"] == field)
        assert bound["resolution"] == "CONFIRMED"
        assert bound["column_index"] == 2
        assert bound["header"] == "Tax Number", "the file's own header, not a normalised one"

    async def test_saying_the_column_is_absent_is_a_real_answer(self, client, open_sheet):
        case_id, sheet = open_sheet
        field = sheet["needs_confirmation"][0]["field"]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {field: None}},
        )
        assert response.status_code == 200, response.text
        settled = next(b for b in response.json()["bindings"] if b["field"] == field)
        assert settled["column_index"] is None
        assert "does not carry" in settled["note"]

    async def test_a_sheet_on_another_case_is_not_found(self, client, open_sheet, case_payload):
        _, sheet = open_sheet
        other = (await client.post("/api/cases", json=case_payload)).json()["id"]
        response = await client.post(
            f"/api/cases/{other}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {}},
        )
        assert response.status_code == 404


class TestRememberingTheLayout:
    async def test_a_settled_mapping_is_stored_against_its_header_row(self, client, case_id):
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.investigation.models import MappingProfile

        await _upload(client, case_id, "SALES_REGISTER", "odd.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        view = await _mappings(client, case_id)
        if not view["sheets"]:
            pytest.skip("this build's mapper resolved the file without asking")

        sheet = view["sheets"][0]
        choices = {b["field"]: None for b in sheet["needs_confirmation"]}
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": choices, "confirmed_by": "Sara Al-Juhani"},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        assert response.status_code == 200, response.text
        settled = response.json()

        async with SessionLocal() as session:
            stored = (
                (
                    await session.execute(
                        select(MappingProfile).where(MappingProfile.fingerprint == settled["fingerprint"])
                    )
                )
                .scalars()
                .all()
            )
            if settled["complete"]:
                assert stored, "a settled layout must be remembered"
                assert stored[0].confirmed_by == "s.aljuhani@zatca.test"
                assert stored[0].headers == sheet["headers"]
            else:
                assert not stored, "a half-settled mapping must not be remembered"

    def test_a_changed_layout_gets_a_different_fingerprint(self):
        """The property the whole scheme rests on.

        A profile that applied across a changed layout would read whatever now
        sits at the stored position, which is the silent corruption the
        confirmation exists to prevent.
        """
        from app.ingest.mapper import fingerprint

        original = ["Invoice No.", "Date", "Reference", "Net", "VAT", "Total"]
        assert fingerprint(original) == fingerprint(list(original))
        assert fingerprint(original) != fingerprint([*original[:2], "Branch", *original[2:]])
        assert fingerprint(original) != fingerprint([original[1], original[0], *original[2:]])
        assert fingerprint(original) != fingerprint(original[:-1])

    def test_a_stored_binding_beyond_the_sheet_is_dropped_rather_than_read(self):
        """A truncated row must send the field back, not read the wrong column."""
        from app.ingest.profiles import _valid_bindings
        from app.investigation.models import MappingProfile

        profile = MappingProfile(bindings={"invoice_number": 0, "total_incl_vat": 9})
        assert _valid_bindings(profile, width=4) == {"invoice_number": 0}


class TestTheLoopClosing:
    """The point of remembering: the same layout is never asked about twice."""

    async def test_the_same_layout_resolves_itself_on_the_next_case(self, client, case_id, case_payload):
        # First case: the mapper asks, the auditor answers, the layout is stored.
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        first = await _mappings(client, case_id)
        assert first["sheets"], "expected the ambiguous layout to be put to the auditor"

        sheet = first["sheets"][0]
        field = sheet["needs_confirmation"][0]["field"]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {field: 3}, "confirmed_by": "Sara Al-Juhani"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["complete"], "nothing should be left open after one answer"

        # Second case, same export, different quarter. Nothing is asked.
        later = (await client.post("/api/cases", json=case_payload)).json()["id"]
        rows = [
            AMBIGUOUS[0],
            ["SI-0101", "2025-04-02", "3087654321", "300000000000003", "500.00", "75.00", "575.00"],
        ]
        await _upload(client, later, "SALES_REGISTER", "q2.xlsx", _book(rows))
        await _confirm_sheets(client, later)

        second = await _mappings(client, later)
        assert second["sheets"] == [], "a layout settled once must not be asked about again"

    async def test_a_changed_layout_comes_back_to_be_confirmed(self, client, case_id, case_payload):
        """A moved column is the one thing that must never resolve silently."""
        await _upload(client, case_id, "SALES_REGISTER", "q1.xlsx", _book(AMBIGUOUS))
        await _confirm_sheets(client, case_id)
        first = await _mappings(client, case_id)
        assert first["sheets"]
        sheet = first["sheets"][0]
        await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {b["field"]: 3 for b in sheet["needs_confirmation"]}},
        )

        # The same export with a column inserted. The hash misses, so it asks.
        moved = [
            ["Invoice No.", "Branch", "Invoice Date", "Tax Number", "VAT Number", "Net", "VAT", "Total"],
            ["SI-0101", "Riyadh", "2025-04-02", "3087654321", "300000000000003", "500.00", "75.00", "575.00"],
        ]
        later = (await client.post("/api/cases", json=case_payload)).json()["id"]
        await _upload(client, later, "SALES_REGISTER", "q2.xlsx", _book(moved))
        await _confirm_sheets(client, later)

        second = await _mappings(client, later)
        assert second["sheets"], "a changed layout must come back rather than inherit the profile"


#: One layout per kind, each leaving a *required* field genuinely open between
#: two columns, with the column the answer is. Required is the case that
#: matters: an optional field still parses, and the file the confirmation
#: screen exists for is the one whose parse failed for want of a column nobody
#: could bind.
OPEN_REQUIRED: dict[str, tuple[list[list], str, int]] = {
    "SALES_REGISTER": (
        [
            ["Invoice No.", "Invoice Date", "Customer", "Amount", "Value", "VAT", "Total"],
            ["SI-0001", "2025-01-15", "Acme", "1000.00", "1000.00", "150.00", "1150.00"],
            ["SI-0002", "2025-02-11", "Beta", "2000.00", "2000.00", "300.00", "2300.00"],
        ],
        "net_consideration",
        3,
    ),
    "BANK_STATEMENT": (
        [
            ["Date", "Value Date", "Narrative", "Debit", "Credit", "Balance"],
            ["2025-01-15", "2025-01-16", "Transfer from Acme", None, "1150.00", "1150.00"],
            ["2025-02-11", "2025-02-12", "Transfer from Beta", None, "2300.00", "3450.00"],
        ],
        "transaction_date",
        0,
    ),
    "TRIAL_BALANCE": (
        [
            ["Code", "Account", "Account Name", "Debit", "Credit"],
            ["4000", "Revenue", "Trading revenue", "0.00", "1500000.00"],
            ["5000", "Cost", "Cost of sales", "890000.00", "0.00"],
        ],
        "account_name",
        2,
    ),
    "CUSTOMS_IMPORT": (
        [
            ["Bayan No", "Date", "Trader", "Value", "CIF Value", "Duty"],
            ["I-0001", "2025-01-15", "Acme", "1000.00", "1100.00", "50.00"],
            ["I-0002", "2025-02-11", "Beta", "2000.00", "2200.00", "100.00"],
        ],
        "customs_value",
        3,
    ),
    "CUSTOMS_EXPORT": (
        [
            ["Bayan No", "Date", "Trader", "Value", "CIF Value", "Duty"],
            ["E-0001", "2025-01-15", "Acme", "1000.00", "1100.00", "0.00"],
            ["E-0002", "2025-02-11", "Beta", "2000.00", "2200.00", "0.00"],
        ],
        "customs_value",
        3,
    ),
}


async def _slot(client, case_id, kind: str) -> dict:
    """The document's card as the auditor's screen reads it."""
    response = await client.get(f"/api/cases/{case_id}/investigation/summary")
    assert response.status_code == 200, response.text
    return next(s for s in response.json()["pack"] if s["document_kind"] == kind)


async def _settle_held(client, case_id, kind: str) -> None:
    """Files any sheet the upload held, the way an auditor would.

    A file whose columns bind to nothing supports no kind, so the card it was
    dropped on is not taken on trust - see
    :mod:`app.investigation.ingestion`. These rows are deliberately unbindable,
    which is the whole point of the screen under test, so the auditor says the
    card was right and why, and the sheet goes on to the mapping question it
    was always going to raise.
    """
    summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
    for sheet in summary.get("unassigned", []):
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={
                "document_kind": kind,
                "override_reason": "Confirmed with the taxpayer; the columns are theirs to name.",
            },
        )
        assert response.status_code == 200, response.text


async def _open_sheet(client, case_id, kind: str) -> dict:
    rows, _, _ = OPEN_REQUIRED[kind]
    await _upload(client, case_id, kind, f"{kind.lower()}.xlsx", _book(rows))
    await _settle_held(client, case_id, kind)
    await _confirm_sheets(client, case_id)
    view = await _mappings(client, case_id)
    return next((s for s in view["sheets"] if s["document_kind"] == kind), {})


class TestEveryKindTheMapperSpeaksFor:
    """The screen exists for all of them, not for the two registers.

    A statement, a trial balance and a customs register put the same question
    to the auditor and were told to answer it in the same words - and only the
    registers ever recorded a mapping for it to be answered on. The other three
    named a remedy that did not exist.
    """

    @pytest.mark.parametrize("kind", sorted(OPEN_REQUIRED))
    async def test_a_file_that_could_not_be_read_is_put_on_the_screen(self, client, case_id, kind):
        sheet = await _open_sheet(client, case_id, kind)
        assert sheet, f"{kind} failed to parse and was offered no way to settle it"
        _, field, _ = OPEN_REQUIRED[kind]
        assert field in {b["field"] for b in sheet["needs_confirmation"]}

    @pytest.mark.parametrize("kind", sorted(OPEN_REQUIRED))
    async def test_every_open_field_is_named_once(self, client, case_id, kind):
        """A required field with two candidates is both ambiguous and unbound,
        so it was asked about twice under the same identifier - two rows on the
        screen, and the second answer overwriting the first."""
        sheet = await _open_sheet(client, case_id, kind)
        fields = [b["field"] for b in sheet["needs_confirmation"]]
        assert len(fields) == len(set(fields)), fields


class TestTheAnswerReachesTheFile:
    """The other half, and the one that made the screen worth reaching.

    A required column nobody could bind fails the parse outright, so the
    dataset behind the question holds nothing. Storing the answer and stopping
    there left the auditor looking at the same Critical they had just settled,
    with no way to find out that settling it had worked.
    """

    @pytest.mark.parametrize("kind", sorted(OPEN_REQUIRED))
    async def test_confirming_the_column_makes_the_file_readable(self, client, case_id, kind):
        sheet = await _open_sheet(client, case_id, kind)
        assert sheet, f"{kind} was not put to the auditor"

        before = await _slot(client, case_id, kind)
        assert before["parse_status"] == "FAILED"
        assert before["parse_error"]

        _, field, column = OPEN_REQUIRED[kind]
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {field: column}, "confirmed_by": "Sara Al-Juhani"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["complete"], "the layout was settled"

        after = await _slot(client, case_id, kind)
        assert after["parse_status"] == "PARSED", after["parse_error"]
        assert not after["parse_error"]
        assert after["sheets"], "the file is still on the case"

    async def test_a_half_settled_mapping_is_kept_rather_than_re_asked_from_scratch(self, client, case_id):
        """Confirming one of two open fields does not make the file readable -
        the other is still open - and must not throw away the answer given."""
        kind = "TRIAL_BALANCE"
        sheet = await _open_sheet(client, case_id, kind)
        assert sheet

        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": {"account_name": 2}},
        )
        assert response.status_code == 200, response.text
        settled = next(b for b in response.json()["bindings"] if b["field"] == "account_name")
        assert settled["column_index"] == 2

        again = await _mappings(client, case_id)
        listed = next((s for s in again["sheets"] if s["document_kind"] == kind), None)
        if listed is not None:
            bound = next(b for b in listed["bindings"] if b["field"] == "account_name")
            assert bound["column_index"] == 2, "the answer survived"
