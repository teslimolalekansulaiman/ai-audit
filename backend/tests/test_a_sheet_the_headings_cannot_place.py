"""A sheet the headings cannot place, read from its rows.

A purchase register whose export heads its supplier column "اسم العميل" -
customer name - was dropped on the purchase register card and held: its
headings read as a sales register. Every line of it says "مشتريات نقدى", cash
purchases. And once filed it still could not be read, because two columns are
headed as tax - "ضريبة الاصناف", VAT on the items, and "ضريبة بعد الخصم", VAT
after the discount - and the headings cannot say which is the tax charged.

Both are questions about what the cells hold, and no list of words settles
them. So a model reads the rows, and what it says is checked before it counts:
a reading of what the sheet is quotes cells, and a quote not in its cell is
discarded with the reading; a column it places must be free, the shape of the
field, and - for amounts - borne out by the rows' own sums. Nothing it says
overrides an auditor, and where no model is configured nothing changes.

The model is scripted here: what is under test is what the engine does with an
answer, right or wrong, and never whether a model would give it.
"""

import io
import json

import pytest
from openpyxl import Workbook

import app.llm.service as llm_service
from app.ai.sheet_reader import check_columns, checked_quotes, open_fields
from app.domain.documents import DocumentKind
from app.ingest import parse_register
from app.llm.types import CompletionResult

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The register as one taxpayer's system exported it: five empty rows, then the
#: headings, then three cash purchases.
HEADINGS = [
    "رقم الفاتوره",
    "نوع المعامله",
    "الرقم الضريبي",
    "اسم العميل",
    "التاريخ",
    "الوصف",
    "تاريخ الاستحقاق",
    "ضريبة الاصناف",
    "خصم",
    "الصافى",
    "ضريبة بعد الخصم",
    "الاجمالي بالتكالبف الاضافية",
    "الصافي المستحق",
]
LINES = [
    [1, "مشتريات نقدى", 300002222555503, "AAA3M", "2026-04-24", None, "2026-04-24",
     88695.65, 0, 591304.35, 88695.65, 680000, 88695.65],
    [2, "مشتريات نقدى", 300002222555503, "AAA3M", "2026-05-27", None, "2026-05-27",
     65217.39, 0, 434782.61, 65217.39, 500000, 65217.39],
    [3, "مشتريات نقدى", 311001100117703, "A0M0", "2026-06-29", "سيارة-لاندكروزر", "2026-06-29",
     202173.91, 0, 1347826.09, 202173.91, 1550000, 202173.91],
]  # fmt: skip
REGISTER = [[None] * len(HEADINGS)] * 5 + [HEADINGS, *LINES]

#: What a model reading the rows would say, and the cells it would quote.
PURCHASES = {
    "kind": "PURCHASE_REGISTER",
    "evidence": [{"cell": "B7", "quote": "مشتريات نقدى"}],
    "reason": "Every line is typed as a cash purchase; 'customer' is the export's word for the party.",
}
COLUMNS = {
    "columns": [
        {"field": "vendor_name", "column": "D", "absent": False, "reason": "Who the purchase was from."},
        {"field": "input_vat", "column": "K", "absent": False, "reason": "The VAT after the discount."},
        {"field": "recoverable_flag", "column": "", "absent": True, "reason": "'خصم' is a discount amount."},
    ]
}


def book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def scripted(monkeypatch, replies: dict, calls: list | None = None) -> None:
    """Every model call answered from a script, by the agent making it.

    An agent with no script gets the offline stand-in, which is what any
    deployment without a model configured gets.
    """

    async def complete(self, *, role, messages, context=None, **kwargs):
        agent = context.agent if context else ""
        if calls is not None:
            calls.append((agent, messages))
        reply = replies.get(agent, {"stand_in": True})
        return CompletionResult(text=json.dumps(reply), model="scripted")

    monkeypatch.setattr(llm_service.LLMService, "complete", complete)


async def _drop(client, case_id: str, kind: str | None, rows: list[list] = REGISTER) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind} if kind else {},
        files=[("files", ("register.xlsx", book(rows), XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _summary(client, case_id: str) -> dict:
    return (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()


def _slot(summary: dict, kind: str) -> dict:
    return next(slot for slot in summary["pack"] if slot["document_kind"] == kind)


@pytest.mark.asyncio
class TestARegisterHeldOnItsCard:
    async def test_is_filed_there_when_its_rows_say_so(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        summary = await _summary(client, case_id)
        assert summary["unassigned"] == []
        (sheet,) = _slot(summary, "PURCHASE_REGISTER")["sheets"]
        assert sheet["confirmed"] is True
        kind = sheet["reading"]["kind"]
        assert kind["outcome"] == "SETTLED"
        assert kind["evidence"] == [{"cell": "B7", "quote": "مشتريات نقدى"}]
        assert kind["against"]["suggests"] == "SALES_REGISTER", "the headings' objection stays on the record"

    async def test_and_its_columns_are_read_so_its_figures_are(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        card = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")
        assert card["status"] == "VALIDATED"
        assert card["invoice_count"] == 3
        assert card["total_vat"] == "356086.95"
        (sheet,) = card["sheets"]
        assert sheet["columns_open"] is False
        accepted = {answer["field"]: answer for answer in sheet["reading"]["columns"]["accepted"]}
        assert accepted["input_vat"]["header"] == "ضريبة بعد الخصم"
        assert accepted["input_vat"]["basis"] == "arithmetic"
        assert accepted["recoverable_flag"]["basis"] == "absent"

    async def test_the_columns_it_placed_are_labelled_read_not_confirmed(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        from sqlalchemy import select

        from app.db import SessionLocal
        from app.investigation.models import PackSheet

        async with SessionLocal() as handle:
            (sheet,) = (await handle.execute(select(PackSheet))).scalars().all()
        bindings = {binding["field"]: binding for binding in sheet.mapping["bindings"]}
        assert bindings["input_vat"]["resolution"] == "READ_BY_MODEL"
        assert bindings["input_vat"]["column_index"] == 10
        assert bindings["vendor_name"]["resolution"] == "READ_BY_MODEL"
        assert "Read by the model" in bindings["recoverable_flag"]["note"]

    async def test_the_reading_is_blind_to_the_card(self, client, case_id, monkeypatch):
        """The same sheet dropped on two different cards is put to the model in
        the same words: a reader told the expected answer would find it."""
        calls: list = []
        scripted(monkeypatch, {}, calls)
        await _drop(client, case_id, "PURCHASE_REGISTER")
        supplier = ["اسم المورد" if heading == "اسم العميل" else heading for heading in HEADINGS]
        customer = [*REGISTER[:5], supplier, *LINES]
        # A sheet the vocabulary reads as purchases, dropped on the sales card.
        await _drop(client, case_id, "SALES_REGISTER", customer)

        prompts = [messages[-1].content for agent, messages in calls if agent == "sheet_kind"]
        assert len(prompts) == 2
        for prompt in prompts:
            assert "register.xlsx" not in prompt
            assert "Filed as" not in prompt


@pytest.mark.asyncio
class TestAReadingThatDoesNotCount:
    async def test_a_quote_that_is_not_in_its_cell_leaves_the_hold(self, client, case_id, monkeypatch):
        invented = {**PURCHASES, "evidence": [{"cell": "A1", "quote": "Purchase Register"}]}
        scripted(monkeypatch, {"sheet_kind": invented})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        assert sheet["consistency"]["verdict"] == "CONTRADICTED"
        kind = sheet["reading"]["kind"]
        assert kind["read"] is False
        assert kind["discarded"] == 1
        assert "none of the words it quoted is in the cell it named" in kind["note"]

    async def test_a_kind_that_is_not_ours_is_not_read(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": {**PURCHASES, "kind": "PROCUREMENT_LEDGER"}})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        assert sheet["reading"]["kind"]["read"] is False

    async def test_a_reading_of_another_kind_keeps_the_hold_and_says_so(self, client, case_id, monkeypatch):
        sales = {
            "kind": "SALES_REGISTER",
            "evidence": [{"cell": "D6", "quote": "اسم العميل"}],
            "reason": "The party column names the customer.",
        }
        scripted(monkeypatch, {"sheet_kind": sales})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        assert sheet["consistency"]["stated"] == "PURCHASE_REGISTER"
        assert "The model read its rows as a sales register" in sheet["consistency"]["reason"]
        assert sheet["reading"]["kind"]["outcome"] == "HELD"

    async def test_no_model_configured_changes_nothing(self, client, case_id):
        """The offline stand-in is not a reading, and is not recorded as one."""
        await _drop(client, case_id, "PURCHASE_REGISTER")

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        assert sheet["consistency"]["verdict"] == "CONTRADICTED"
        assert sheet["reading"] == {}


@pytest.mark.asyncio
class TestAColumnTheSumsRefuse:
    async def test_a_discount_column_is_not_the_tax(self, client, case_id, monkeypatch):
        wrong = {"columns": [{**COLUMNS["columns"][1], "column": "I"}, *COLUMNS["columns"][::2]]}
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": wrong})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        card = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")
        (sheet,) = card["sheets"]
        assert sheet["columns_open"] is True, "the tax column is still the auditor's question"
        (refused,) = sheet["reading"]["columns"]["rejected"]
        assert refused["field"] == "input_vat"
        assert "do not add up to the gross" in refused["why"]

    async def test_a_required_field_is_not_set_aside_on_the_models_word(self, client, case_id, monkeypatch):
        absent = {"columns": [{"field": "input_vat", "column": "", "absent": True, "reason": "None here."}]}
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": absent})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        (sheet,) = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")["sheets"]
        assert sheet["columns_open"] is True
        assert "the auditor is asked" in sheet["reading"]["columns"]["rejected"][0]["why"]

    async def test_a_layout_is_read_once(self, client, case_id, monkeypatch):
        """Kept with the header row it was read against, and applied on every
        later read of the sheet without asking again."""
        calls: list = []
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS}, calls)
        await _drop(client, case_id, "PURCHASE_REGISTER")
        (sheet,) = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")["sheets"]

        response = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "PURCHASE_REGISTER"},
        )

        assert response.status_code == 200, response.text
        assert [agent for agent, _ in calls].count("sheet_columns") == 1
        assert _slot(await _summary(client, case_id), "PURCHASE_REGISTER")["invoice_count"] == 3

    async def test_a_reply_that_did_not_come_back_is_asked_again(self, client, case_id, monkeypatch):
        """A failed call says nothing about the layout, so it is not kept as
        though it had: the next read of the sheet asks again."""
        calls: list = []
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": "not an answer"}, calls)
        await _drop(client, case_id, "PURCHASE_REGISTER")
        (sheet,) = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")["sheets"]
        assert "columns" not in sheet["reading"]

        await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "PURCHASE_REGISTER"},
        )

        assert [agent for agent, _ in calls].count("sheet_columns") == 2


@pytest.mark.asyncio
class TestASheetDroppedOnNoCard:
    async def test_two_readings_that_disagree_are_left_for_the_auditor(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, None)

        (sheet,) = (await _summary(client, case_id))["unassigned"]
        assert sheet["document_kind"] is None, "neither reading is proposed over the other"
        assert sheet["reading"]["kind"]["outcome"] == "DISPUTES"
        assert "PURCHASE_REGISTER" in [option["document_kind"] for option in sheet["alternatives"]]

        confirmed = await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
        assert confirmed.json()["confirmed"] == 0, "one click does not settle a disagreement"

    async def test_the_auditor_settles_it_without_a_reason_where_the_rows_agree(
        self, client, case_id, monkeypatch
    ):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, None)
        (sheet,) = (await _summary(client, case_id))["unassigned"]

        response = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "PURCHASE_REGISTER"},
        )

        assert response.status_code == 200, response.text
        card = _slot(await _summary(client, case_id), "PURCHASE_REGISTER")
        assert card["invoice_count"] == 3

    async def test_the_auditor_may_still_choose_against_the_model(self, client, case_id, monkeypatch):
        """The headings and the auditor agree; the model is a second opinion."""
        scripted(monkeypatch, {"sheet_kind": PURCHASES})
        await _drop(client, case_id, None)
        (sheet,) = (await _summary(client, case_id))["unassigned"]

        response = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "SALES_REGISTER"},
        )

        assert response.status_code == 200, response.text


class TestTheChecksThemselves:
    def test_a_quote_survives_a_letter_arabic_writes_two_ways(self):
        """ "نقدي" with a final yeh is the same word as the file's "نقدى"."""
        kept, discarded = checked_quotes(REGISTER, [{"cell": "B7", "quote": "مشتريات نقدي"}])

        assert [quote.cell for quote in kept] == ["B7"]
        assert discarded == 0

    def test_a_quote_from_the_wrong_cell_does_not(self):
        kept, discarded = checked_quotes(REGISTER, [{"cell": "C7", "quote": "مشتريات"}])

        assert kept == ()
        assert discarded == 1

    def test_the_fields_asked_about_are_the_ones_that_stop_the_read(self):
        mapping = parse_register(book(REGISTER), DocumentKind.PURCHASE_REGISTER, "Sheet1").mapping

        assert set(open_fields(mapping)) == {"vendor_name", "input_vat", "recoverable_flag"}

    def test_a_column_already_read_is_not_given_again(self):
        mapping = parse_register(book(REGISTER), DocumentKind.PURCHASE_REGISTER, "Sheet1").mapping
        answers = [{"field": "input_vat", "column": "J", "reason": "net"}]

        accepted, rejected = check_columns(REGISTER, mapping, open_fields(mapping), answers)

        assert accepted == ()
        assert "already read as net consideration" in rejected[0].why

    def test_a_column_given_to_two_fields_settles_neither(self):
        mapping = parse_register(book(REGISTER), DocumentKind.PURCHASE_REGISTER, "Sheet1").mapping
        answers = [
            {"field": "input_vat", "column": "K", "reason": "tax"},
            {"field": "vendor_name", "column": "K", "reason": "party"},
        ]

        accepted, rejected = check_columns(REGISTER, mapping, open_fields(mapping), answers)

        assert accepted == ()
        assert {rejection.field for rejection in rejected} == {"input_vat", "vendor_name"}

    def test_an_answer_for_a_field_nobody_asked_about_is_discarded(self):
        mapping = parse_register(book(REGISTER), DocumentKind.PURCHASE_REGISTER, "Sheet1").mapping
        answers = [{"field": "net_consideration", "column": "M", "reason": "net due"}]

        accepted, rejected = check_columns(REGISTER, mapping, open_fields(mapping), answers)

        assert accepted == ()
        assert rejected[0].why == "Not one of the fields that was asked about."


@pytest.mark.asyncio
class TestWhatTheModelPlacedIsTheAuditorsToKeep:
    async def test_it_is_listed_for_review_and_nothing_waits_on_it(self, client, case_id, monkeypatch):
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        await _drop(client, case_id, "PURCHASE_REGISTER")

        work = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()

        assert work["sheets"] == [], "no question is open"
        (read,) = work["read"]
        asked = {binding["field"]: binding for binding in read["needs_confirmation"]}
        assert set(asked) == {"vendor_name", "input_vat", "recoverable_flag"}
        assert asked["input_vat"]["column_index"] == 10
        assert asked["recoverable_flag"]["column_index"] is None

    async def test_keeping_it_remembers_the_layout_so_the_next_file_needs_no_model(
        self, client, case_id, case_payload, monkeypatch
    ):
        calls: list = []
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS}, calls)
        await _drop(client, case_id, "PURCHASE_REGISTER")
        work = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()
        (read,) = work["read"]
        kept = {binding["field"]: binding["column_index"] for binding in read["needs_confirmation"]}

        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{read['sheet_id']}",
            json={"choices": kept},
        )
        assert response.status_code == 200, response.text
        after = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()
        assert after["read"] == [], "kept, it is the auditor's answer now"

        # Another taxpayer's file from the same accounting system.
        taxpayer = {**case_payload["taxpayer"], "tin": "3099999999", "vat_number": "309999999900003"}
        created = await client.post("/api/cases", json={**case_payload, "taxpayer": taxpayer})
        assert created.status_code == 201, created.text
        other = created.json()["id"]
        await _drop(client, other, "PURCHASE_REGISTER")

        assert [agent for agent, _ in calls].count("sheet_columns") == 1
        assert _slot(await _summary(client, other), "PURCHASE_REGISTER")["invoice_count"] == 3


@pytest.mark.asyncio
class TestThePreviewReadsItTheWayTheCardDid:
    async def test_the_rows_read_and_the_tax_column_taken(self, client, case_id, monkeypatch):
        """On its headings alone the preview read none of the three invoices the
        card counts: its tax column is one only the model's reading answered."""
        scripted(monkeypatch, {"sheet_kind": PURCHASES, "sheet_columns": COLUMNS})
        uploaded = await _drop(client, case_id, "PURCHASE_REGISTER")
        document_id = uploaded["accepted"][0]["id"]

        preview = (await client.get(f"/api/cases/{case_id}/documents/{document_id}/preview")).json()

        assert preview["parsed_rows"] == 3
        assert preview["column_roles"]["input_vat"] == 10
