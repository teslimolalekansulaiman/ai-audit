"""Which suppliers sell the taxpayer goods from abroad: read supplier by supplier, agreed by the auditor.

A customs declaration is looked for among the purchases that should stand
behind it, and which purchases those are is a question no column settles. A
supplier abroad may sell services, which cross no border a declaration
records; a supplier in the Kingdom may invoice in dollars and charge VAT on
every line. Before this, a list of four English words over the description
decided it, and could not read an Arabic register at all.

So the evidence is counted in Python - where the file says the supplier is,
the currencies, how many lines charge VAT and at what rate, what they describe
- and read by a model, supplier by supplier. What comes back is checked before
it is stored, it is stored as a proposal, and nothing is matched on a supplier
nobody agreed.

Every case here is synthetic.
"""

import io
import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.ai import import_suppliers as reader
from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.ingest.canonical import field_for
from app.investigation.enums import DatasetKind
from app.investigation.questions import IMPORT_SUPPLIER_QUESTION_KEY as KEY
from app.rules.suppliers import RECORDS, suppliers

from .conftest import attach
from .spec_fixtures import row

D = Decimal
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    for line in rows:
        sheet.append(line)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


REGISTER = [
    "Invoice Number",
    "Invoice Date",
    "Supplier Name",
    "Supplier VAT Number",
    "Country",
    "Description",
    "Invoice Currency",
    "Net Amount",
    "VAT Amount",
    "Total Amount",
]

#: A supplier abroad selling machinery, and one at home invoicing in dollars.
LINES = [
    [
        "SE-0417",
        datetime(2025, 1, 5),
        "Lindqvist Maskin AB",
        "",
        "Sweden",
        "Hydraulic press",
        "EUR",
        41000,
        0,
        41000,
    ],
    [
        "SE-0418",
        datetime(2025, 2, 5),
        "Lindqvist Maskin AB",
        "",
        "Sweden",
        "Press tooling",
        "EUR",
        9000,
        0,
        9000,
    ],
    [
        "EP-77",
        datetime(2025, 1, 9),
        "Eastern Province Contracting",
        "300000000000003",
        "KSA",
        "Milestone 2",
        "USD",
        100000,
        15000,
        115000,
    ],
]

CUSTOMS = [
    "DEC TN Number",
    "Import Name",
    "Currency",
    "Gregorian Date",
    "VAT Amount",
    "Total Expected VAT amount",
]


async def _case_with(client, case_id, *, customs: bool) -> None:
    await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", book([REGISTER, *LINES]))
    if customs:
        declaration = ["7700412", "Importer", "SAR", datetime(2025, 1, 19), 0, 6825]
        await attach(client, case_id, "CUSTOMS_IMPORT", "imports.xlsx", book([CUSTOMS, declaration]))


def _stand_in(answers: dict[str, tuple[str, str]], seen: list | None = None):
    """A reader that answers by supplier name, finding each one's tag in the prompt it is sent."""

    async def run(self, *, case_id, activities, suppliers):
        if seen is not None:
            seen.append(suppliers)
        out = []
        for line in suppliers.splitlines():
            if line.startswith(" ") or " | " not in line:
                continue
            ref, name = line.split(" | ", 1)
            if name in answers:
                label, reason = answers[name]
                out.append({"ref": ref, "label": label, "reason": reason})
        return json.dumps({"suppliers": out})

    return run


# ------------------------------------------------------------- the country
class TestWhereTheSupplierIs:
    def test_the_field_is_on_both_registers_and_never_required(self):
        for kind, name in (
            (DocumentKind.PURCHASE_REGISTER, "vendor_country"),
            (DocumentKind.SALES_REGISTER, "customer_country"),
        ):
            declared = field_for(kind, name)
            assert declared is not None and declared.column == "counterparty_country"
            assert not declared.required and not declared.expected
        assert field_for(DocumentKind.EXEMPT_PURCHASES, "vendor_country") is not None, (
            "the listings read it too"
        )

    @pytest.mark.asyncio
    async def test_a_country_column_is_read_onto_the_line(self, client, case_id, session):
        from app.investigation.models import RegisterRow

        await _case_with(client, case_id, customs=False)
        stated = dict(
            (
                await session.execute(select(RegisterRow.invoice_number, RegisterRow.counterparty_country))
            ).all()
        )
        assert stated == {"SE-0417": "Sweden", "SE-0418": "Sweden", "EP-77": "KSA"}


# --------------------------------------------- what the records say, counted
class TestWhatTheRecordsSayAboutEachSupplier:
    def test_one_supplier_however_its_name_is_spaced_or_cased(self):
        found, unnamed = suppliers(
            [
                (
                    DatasetKind.PURCHASE_REGISTER,
                    [
                        row("A-1", counterparty_name="Lindqvist  Maskin AB"),
                        row("A-2", counterparty_name="lindqvist maskin ab"),
                    ],
                )
            ]
        )
        assert [(s.name, s.lines) for s in found] == [("Lindqvist Maskin AB", 2)]
        assert unnamed == 0

    def test_a_supplier_named_only_by_its_tax_number_is_still_one(self):
        found, _ = suppliers(
            [
                (
                    DatasetKind.PURCHASE_REGISTER,
                    [row("A-1", counterparty_name=None, counterparty_tax_id="310000000000003")],
                )
            ]
        )
        assert [s.name for s in found] == ["Tax number 310000000000003"]

    def test_a_line_naming_nobody_is_counted_and_read_as_nothing(self):
        found, unnamed = suppliers(
            [(DatasetKind.PURCHASE_REGISTER, [row("A-1", counterparty_name=None, counterparty_tax_id=None)])]
        )
        assert found == [] and unnamed == 1

    def test_the_evidence_is_counted_and_never_inferred(self):
        lines = [
            row(
                "A-1",
                counterparty_name="مؤسسة الخليج",
                counterparty_country="KSA",
                invoice_currency="usd",
                description="توريد معدات",
                invoice_date=date(2025, 1, 3),
            ),
            row(
                "A-2",
                counterparty_name="مؤسسة الخليج",
                counterparty_country=None,
                invoice_currency="SAR",
                description="توريد معدات",
                vat_charged=D("0.00"),
                invoice_date=date(2025, 3, 3),
            ),
        ]
        [found], _ = suppliers([(DatasetKind.PURCHASE_REGISTER, lines)])

        assert found.name == "مؤسسة الخليج", "a name is read as written, in its own script"
        assert found.countries == (("KSA", 1),) and found.country_unstated == 1
        assert found.currencies == (("USD", 1), ("SAR", 1))
        assert (found.charging, found.not_charging) == (1, 1)
        assert found.rates == (("15.00%", 1),)
        assert found.descriptions == (("توريد معدات", 2),)
        assert (found.first, found.last) == (date(2025, 1, 3), date(2025, 3, 3))
        assert found.net == D("2000.00") and found.vat == D("150.00")

    def test_every_purchase_file_is_read_except_a_copy_of_another(self):
        assert RECORDS == (
            DatasetKind.PURCHASE_REGISTER,
            DatasetKind.EXEMPT_PURCHASES,
            DatasetKind.REVERSE_CHARGE_PURCHASES,
        )


class TestWhatTheReaderIsShown:
    def test_where_it_is_its_currency_its_vat_and_what_it_sold(self):
        [found], _ = suppliers(
            [
                (
                    DatasetKind.PURCHASE_REGISTER,
                    [
                        row(
                            "SE-1",
                            counterparty_name="Lindqvist Maskin AB",
                            counterparty_country="Sweden",
                            invoice_currency="EUR",
                            vat_charged=D("0.00"),
                            description="Hydraulic press",
                        )
                    ],
                )
            ]
        )
        said = reader.supplier_as_text("S1", found)

        assert said.splitlines()[0] == "S1 | Lindqvist Maskin AB"
        assert "country stated: Sweden on 1" in said
        assert "currency: EUR on 1" in said
        assert "VAT: charged on 0 of 1 line(s); nil on 1" in said
        assert 'described as: "Hydraulic press" (1)' in said

    def test_what_the_lines_do_not_state_is_said_as_unstated(self):
        [found], _ = suppliers([(DatasetKind.PURCHASE_REGISTER, [row("A-1", counterparty_country=None)])])
        assert "country stated: not stated on any of its 1 line(s)" in reader.supplier_as_text("S1", found)


# ------------------------------------------------- what comes back, checked
class _Agent:
    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    async def run(self, *, case_id, activities, suppliers):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(suppliers) if callable(self.reply) else self.reply


def _two():
    found, _ = suppliers(
        [
            (
                DatasetKind.PURCHASE_REGISTER,
                [
                    row("A-1", counterparty_name="Lindqvist Maskin AB", counterparty_country="Sweden"),
                    row("A-2", counterparty_name="Eastern Province Contracting"),
                ],
            )
        ]
    )
    return found


class TestWhatComesBackIsChecked:
    @pytest.mark.asyncio
    async def test_the_three_answers_are_stored_as_reading_labels(self):
        agent = _Agent(
            json.dumps(
                {
                    "suppliers": [
                        {"ref": "S1", "label": "IMPORTED_GOODS", "reason": "Sweden, no VAT, a press."},
                        {"ref": "S2", "label": "NOT_IMPORTED_GOODS", "reason": "Charges VAT."},
                    ]
                }
            )
        )
        read = await reader.read_import_suppliers(agent, case_id="C-1", suppliers=_two())

        assert read.read
        assert [(v.key, v.label) for v in read.verdicts] == [
            ("lindqvist maskin ab", Label.ENGAGES),
            ("eastern province contracting", Label.NOT_ENGAGED),
        ]

    @pytest.mark.asyncio
    async def test_an_answer_for_a_supplier_nobody_sent_is_dropped_and_counted(self):
        agent = _Agent(json.dumps({"suppliers": [{"ref": "S9", "label": "UNCLEAR", "reason": "?"}]}))
        read = await reader.read_import_suppliers(agent, case_id="C-1", suppliers=_two())
        assert read.verdicts == () and read.unknown == 1 and read.unanswered == 2

    @pytest.mark.asyncio
    async def test_an_answer_outside_the_three_leaves_the_supplier_unread(self):
        agent = _Agent(
            json.dumps({"suppliers": [{"ref": "S1", "label": "PROBABLY_IMPORTED", "reason": "?"}]})
        )
        read = await reader.read_import_suppliers(agent, case_id="C-1", suppliers=_two())
        assert read.verdicts == () and read.invented == 1 and read.unanswered == 1

    @pytest.mark.asyncio
    async def test_a_reason_citing_a_figure_it_was_not_given_loses_that_sentence(self):
        agent = _Agent(
            json.dumps(
                {
                    "suppliers": [
                        {
                            "ref": "S1",
                            "label": "IMPORTED_GOODS",
                            "reason": "Sweden, and no VAT on the line. That is 47,151.00 landed.",
                        }
                    ]
                }
            )
        )
        read = await reader.read_import_suppliers(agent, case_id="C-1", suppliers=_two())

        [verdict] = read.verdicts
        assert "47,151.00" not in verdict.reason
        assert verdict.reason.startswith("Sweden, and no VAT on the line.")
        assert read.unsourced == 1

    @pytest.mark.asyncio
    async def test_a_batch_that_fails_leaves_its_suppliers_unread_and_the_rest_read(self, monkeypatch):
        monkeypatch.setattr(reader, "BATCH", 1)
        answers = iter(
            [
                RuntimeError("down"),
                json.dumps({"suppliers": [{"ref": "S2", "label": "UNCLEAR", "reason": "?"}]}),
            ]
        )

        class _Flaky:
            async def run(self, **_):
                reply = next(answers)
                if isinstance(reply, Exception):
                    raise reply
                return reply

        read = await reader.read_import_suppliers(_Flaky(), case_id="C-1", suppliers=_two())
        assert [v.key for v in read.verdicts] == ["eastern province contracting"]
        assert read.unanswered == 1

    @pytest.mark.asyncio
    async def test_nothing_read_says_why(self):
        read = await reader.read_import_suppliers(
            _Agent(RuntimeError("down")), case_id="C-1", suppliers=_two()
        )
        assert not read.read and "RuntimeError" in read.reason


# ------------------------------------------------------ the auditor agrees
@pytest.mark.asyncio
class TestTheAuditorAgrees:
    async def _read(self, client, case_id, monkeypatch, answers, seen=None):
        from app.ai import agents

        monkeypatch.setattr(agents.ImportSupplierAgent, "run", _stand_in(answers, seen))
        response = await client.post(f"/api/cases/{case_id}/investigation/imports/suppliers/read")
        assert response.status_code == 200, response.text
        return response.json()

    async def test_proposals_are_stored_and_count_for_nothing_until_agreed(
        self, client, case_id, monkeypatch
    ):
        await _case_with(client, case_id, customs=True)
        seen: list = []
        view = await self._read(
            client,
            case_id,
            monkeypatch,
            {
                "Lindqvist Maskin AB": ("IMPORTED_GOODS", "Sweden, no VAT."),
                "Eastern Province Contracting": ("NOT_IMPORTED_GOODS", "Charges VAT at 15.00%."),
            },
            seen,
        )
        assert "country stated: Sweden on 2" in seen[0]
        assert (view["total"], view["proposed"], view["confirmed"]) == (2, 2, 0)
        assert view["lines"]["unread"] == 3, "counted by what was agreed, and nothing was"
        assert view["declarations"] == 1

    async def test_a_proposal_is_never_written_over(self, client, case_id, monkeypatch):
        await _case_with(client, case_id, customs=True)
        await self._read(client, case_id, monkeypatch, {"Lindqvist Maskin AB": ("IMPORTED_GOODS", "first")})
        view = await self._read(
            client,
            case_id,
            monkeypatch,
            {
                "Lindqvist Maskin AB": ("NOT_IMPORTED_GOODS", "second"),
                "Eastern Province Contracting": ("NOT_IMPORTED_GOODS", "Charges VAT."),
            },
        )
        lindqvist = next(s for s in view["suppliers"] if s["name"] == "Lindqvist Maskin AB")
        assert lindqvist["reading"]["reason"] == "first"

    async def test_agreeing_a_proposal_and_answering_one_yourself(self, client, case_id, monkeypatch):
        await _case_with(client, case_id, customs=True)
        view = await self._read(
            client,
            case_id,
            monkeypatch,
            {
                "Lindqvist Maskin AB": ("IMPORTED_GOODS", "Sweden, no VAT."),
                "Eastern Province Contracting": ("IMPORTED_GOODS", "Dollars."),
            },
        )
        base = f"/api/cases/{case_id}/investigation/imports/suppliers"
        keys = {s["name"]: s["key"] for s in view["suppliers"]}

        agreed = (await client.post(f"{base}/confirm", json={"keys": [keys["Lindqvist Maskin AB"]]})).json()
        assert agreed["changed"] == 1
        answered = await client.post(
            f"{base}/answer", json={"key": keys["Eastern Province Contracting"], "label": "NOT_ENGAGED"}
        )
        assert answered.status_code == 200, answered.text
        view = answered.json()

        assert view["confirmed"] == 2
        assert view["lines"]["imported"] == 2 and view["lines"]["not_imported"] == 1
        eastern = next(s for s in view["suppliers"] if s["name"] == "Eastern Province Contracting")
        assert eastern["reading"] == {
            "label": "NOT_ENGAGED",
            "standing": "NOT_IMPORTED",
            "reason": "Dollars.",
            "confirmed": True,
        }

    async def test_an_answer_about_a_supplier_this_case_does_not_carry_is_refused(self, client, case_id):
        await _case_with(client, case_id, customs=True)
        base = f"/api/cases/{case_id}/investigation/imports/suppliers"
        missing = await client.post(f"{base}/answer", json={"key": "nobody", "label": "ENGAGES"})
        assert missing.status_code == 404
        wrong = await client.post(f"{base}/answer", json={"key": "lindqvist maskin ab", "label": "EXCLUDED"})
        assert wrong.status_code == 422

    async def test_suppliers_are_read_before_a_round_only_where_declarations_wait_on_them(
        self, client, case_id, monkeypatch, session
    ):
        from app.ai import agents
        from app.investigation import import_suppliers
        from app.investigation.models import ReceiptReading

        monkeypatch.setattr(
            agents.ImportSupplierAgent,
            "run",
            _stand_in({"Lindqvist Maskin AB": ("IMPORTED_GOODS", "Sweden, no VAT.")}),
        )
        await _case_with(client, case_id, customs=False)
        llm = SimpleNamespace()  # the reader is stood in for, so no model is reached
        case = uuid.UUID(case_id)
        await import_suppliers.read_before_round(case, llm)  # type: ignore[arg-type]
        stored = (
            (await session.execute(select(ReceiptReading).where(ReceiptReading.question == KEY)))
            .scalars()
            .all()
        )
        assert stored == [], "nothing waits on the suppliers, so nothing was read"
        assert await import_suppliers.pending(session, case) == 0

        declaration = ["7700412", "Importer", "SAR", datetime(2025, 1, 19), 0, 6825]
        await attach(client, case_id, "CUSTOMS_IMPORT", "imports.xlsx", book([CUSTOMS, declaration]))
        await import_suppliers.read_before_round(case, llm)  # type: ignore[arg-type]
        session.expire_all()
        stored = (
            (await session.execute(select(ReceiptReading).where(ReceiptReading.question == KEY)))
            .scalars()
            .all()
        )
        assert [(r.wording, r.label, r.confirmed) for r in stored] == [
            ("Lindqvist Maskin AB", "ENGAGES", False)
        ]
        assert await import_suppliers.pending(session, case) == 2


@pytest.mark.asyncio
class TestTheyAreCountedWhereTheWorkIs:
    async def test_the_pre_round_list_and_the_badge_count_them_alike(self, client, case_id, session):
        from app.investigation import readings

        await _case_with(client, case_id, customs=True)
        pending = (await client.get(f"/api/cases/{case_id}/investigation/pending")).json()
        [queue] = [
            item for item in pending["items"] if item["label"] == "Which suppliers sell goods from abroad"
        ]

        assert queue["waiting"] == 2 and queue["settle_at"] == "READINGS"
        assert not queue["blocks_the_round"]
        badge = await readings.outstanding(session, uuid.UUID(case_id))
        assert badge >= 2

    async def test_with_nothing_to_match_nothing_is_asked(self, client, case_id):
        await _case_with(client, case_id, customs=False)
        pending = (await client.get(f"/api/cases/{case_id}/investigation/pending")).json()
        assert not [item for item in pending["items"] if "suppliers" in item["label"].lower()]


# ------------------------------------------ the check that used a word list
class TestTheZeroVatCheckReadsTheSuppliers:
    def _outcome(self, readings=None):
        import app.rules  # noqa: F401
        from app.rules.registry import get_rule

        from .spec_fixtures import case

        lines = [
            row(
                "IM-1",
                counterparty_name="Lindqvist Maskin AB",
                vat_charged=D("0.00"),
                description="Import shipment, customs clearance",
            ),
            row("LC-1", counterparty_name="Eastern Province Contracting"),
        ]
        return get_rule("PR-IMP-001").evaluate(case(purchases=lines, readings=readings or {}))

    def test_a_word_in_the_description_no_longer_makes_a_line_an_import(self):
        outcome = self._outcome()
        assert outcome.metrics["from_suppliers_abroad"] == "0"
        assert outcome.metrics["supplier_not_agreed"] == "1"
        assert "whether they are imports is not established" in outcome.summary

    def test_an_agreed_supplier_is_what_makes_it_one(self):
        from app.investigation.receipts import fingerprint

        agreed = {
            KEY: {fingerprint("Lindqvist Maskin AB"): SimpleNamespace(label=Label.ENGAGES, confirmed=True)}
        }
        outcome = self._outcome(agreed)
        assert outcome.metrics["from_suppliers_abroad"] == "1"
        assert "a customs declaration should stand behind" in outcome.summary

    def test_the_rule_layer_holds_no_list_of_import_words(self):
        from pathlib import Path

        from .test_engine_neutrality import _literals

        source = Path(__file__).resolve().parents[1] / "app" / "rules" / "registers.py"
        assert not [literal for literal in _literals(source) if "shipment" in literal.lower()]
