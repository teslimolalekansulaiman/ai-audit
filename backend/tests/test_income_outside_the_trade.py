"""Income outside the trade, on a return that declares no exempt supply.

A business that earns interest on its deposits, lets a property or sells an
asset makes supplies besides the one it trades in, and a supply carrying no tax
is the one fact that stops input tax being deducted whole. A return declaring
no exempt supply and deducting every riyal of input tax is filed on the footing
that there is none, and nothing on the platform put that footing to the test:
the bank's question listed interest and the sale of an asset among the things
that are not payment for a supply, so it took out of the deposits comparison
exactly the receipts such a return is silent about, and no check read the books'
other income against the return at all.

The bank's question now reads both as supplies - which they are, and which the
comparison against every supply the return declares needs them to be - and
says which business each supply was made in. A check puts what the books and
the bank show outside the trade against a return declaring no exempt supply,
and asks. It never decides which supply is exempt, and it puts no figure of tax
on the answer: how a deduction is divided once one is exempt is a method the
regulation states and the corpus does not yet hold.
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from urllib.parse import quote

import pytest
from openpyxl import Workbook

from app.ai.criteria import Label
from app.domain.accounts import AccountRole
from app.investigation.enums import RuleStatus
from app.investigation.flags import DEFINITIONS_BY_CODE, consolidate
from app.investigation.questions import (
    IN_THE_TRADE,
    OTHER_NON_SUPPLY,
    OUTSIDE_THE_TRADE,
    RECEIPT_QUESTION_KEY,
)
from app.investigation.receipts import RECEIPT_QUESTION, Reading, fingerprint
from app.rules.recon_bridges import bank_receipts
from app.rules.registry import all_rules, execute

from .conftest import attach
from .spec_fixtures import account, bank, bank_line, case, vat_return

D = Decimal
CODE = "EV-EXM-001"


def _return(*, exempt: str | None = "0.00", deducted: str | None = "150000.00"):
    amounts = {} if exempt is None else {"exempt_sales": D(exempt)}
    vats = {} if deducted is None else {"standard_rated_purchases": D(deducted)}
    return vat_return(amounts=amounts, vats=vats)


def _deposit(description: str, amount: str):
    return bank_line(description=description, deposit_amount=D(amount), withdrawal_amount=None)


def _read(wording: str, label: Label = Label.ENGAGES, *, business: str = "", under: str = ""):
    return Reading(
        wording=wording,
        key=fingerprint(wording),
        label=label,
        reason="because",
        disqualifier=under,
        engaged_under=business,
        confirmed=True,
    )


def _chart(*, other: str | None = None, settled: bool = True):
    accounts = [
        account("1100", "Bank", debit=D("500000.00"), role=AccountRole.CASH_AND_BANK),
        account("2100", "Input VAT", debit=D("150000.00"), role=AccountRole.VAT_INPUT),
        account(
            "3100", "Capital", credit=D("650000.00"), role=AccountRole.EQUITY_CAPITAL if settled else None
        ),
    ]
    if other is not None:
        accounts.append(account("4900", "Finance income", credit=D(other), role=AccountRole.REVENUE_OTHER))
    return accounts


def _check(**documents):
    ctx = case(returned=documents.pop("returned", _return()), **documents)
    [found] = [e for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == CODE])]
    return found


def _outcome(**documents):
    return _check(**documents).outcome


def _statement(*pairs):
    lines = [_deposit(wording, amount) for wording, amount, _ in pairs]
    readings = {fingerprint(wording): read for wording, _, read in pairs if read is not None}
    return {"statement": bank(lines), "readings": {RECEIPT_QUESTION_KEY: readings}}


class TestTheQuestionPutToTheBank:
    def test_interest_and_an_asset_sold_are_no_longer_named_as_not_a_supply(self):
        """Declared sales are every supply the return declares, exempt ones
        included, so money received for a supply outside the trade belongs on
        the comparable side of rule 22."""
        other = next(d.fact for d in RECEIPT_QUESTION.exceptions if d.key == OTHER_NON_SUPPLY)
        assert "interest" not in other.lower()
        assert "asset" not in other.lower()
        assert "interest" in RECEIPT_QUESTION.criteria

    def test_a_supply_is_placed_in_the_trade_or_outside_it(self):
        assert RECEIPT_QUESTION.limb_keys == (IN_THE_TRADE, OUTSIDE_THE_TRADE)

    def test_both_stay_in_the_comparison_and_the_second_is_counted_apart(self):
        documents = _statement(
            ("customer payment", "100000.00", _read("customer payment", business=IN_THE_TRADE)),
            ("deposit interest", "25000.00", _read("deposit interest", business=OUTSIDE_THE_TRADE)),
            ("collection", "5000.00", _read("collection")),
        )
        received = bank_receipts(case(returned=_return(), **documents))
        assert received.comparable == D("130000.00")
        assert received.outside_the_trade == D("25000.00")
        # Paid for a supply, placed in neither business: still compared, and
        # what stops a figure for the supplies outside the trade being final.
        assert received.unsorted == D("5000.00")

    def test_a_business_is_never_read_off_a_line_that_is_not_a_supply(self):
        documents = _statement(
            (
                "insurance settlement",
                "9000.00",
                _read("insurance settlement", Label.NOT_ENGAGED, business=OUTSIDE_THE_TRADE),
            ),
        )
        received = bank_receipts(case(returned=_return(), **documents))
        assert received.outside_the_trade == D("0.00")


class TestWhatItNeedsBeforeItAsks:
    def test_a_return_stating_no_exempt_sales_cannot_be_read(self):
        outcome = _outcome(returned=_return(exempt=None), books=_chart(other="40000.00"))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "exempt" in outcome.skipped_reason

    def test_nothing_deducted_is_nothing_to_divide(self):
        outcome = _outcome(returned=_return(deducted=None), books=_chart(other="40000.00"))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "deducts no input tax" in outcome.skipped_reason

    def test_a_return_declaring_exempt_supplies_is_not_filed_as_if_there_were_none(self):
        outcome = _outcome(returned=_return(exempt="80000.00"), books=_chart(other="40000.00"))
        assert outcome.status is RuleStatus.PASSED
        assert "not tested here" in outcome.summary

    def test_with_neither_books_nor_bank_it_did_not_look(self):
        outcome = _outcome()
        assert outcome.status is RuleStatus.NOT_RUN
        assert "trial balance" in outcome.skipped_reason
        assert "bank statement" in outcome.skipped_reason


class TestTheBooks:
    def test_other_income_is_asked_about(self):
        outcome = _outcome(books=_chart(other="40000.00"))
        assert outcome.status is RuleStatus.WARNING
        assert outcome.amount_affected == D("40000.00")
        assert outcome.vat_impact is None
        assert "ask what the income is" in outcome.summary

    def test_a_settled_chart_with_none_says_so(self):
        outcome = _outcome(books=_chart())
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 1

    def test_a_chart_still_being_read_does_not_pass(self):
        """The account nobody has placed may be the other income."""
        outcome = _outcome(books=_chart(settled=False))
        assert outcome.status is RuleStatus.NOT_RUN

    def test_books_holding_none_do_not_pass_over_a_statement_nobody_has_read(self):
        """A project company's books held no income account - what its deposits
        earned went to the cost of the project - while its statement carried
        credits worded as interest that nobody could yet place. The books alone
        said nothing was there; the bank, unread, is where it was."""
        outcome = _outcome(books=_chart(), **_statement(("interest income", "1200000.00", None)))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "not yet read" in outcome.skipped_reason


class TestTheBank:
    def test_money_received_outside_the_trade_is_asked_about(self):
        outcome = _outcome(
            **_statement(
                ("customer payment", "100000.00", _read("customer payment", business=IN_THE_TRADE)),
                ("deposit interest", "25000.00", _read("deposit interest", business=OUTSIDE_THE_TRADE)),
            )
        )
        assert outcome.status is RuleStatus.WARNING
        assert outcome.amount_affected == D("25000.00")

    def test_a_supply_placed_in_neither_business_does_not_pass(self):
        outcome = _outcome(**_statement(("collection", "5000.00", _read("collection"))))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "not yet read" in outcome.skipped_reason

    def test_a_credit_nobody_read_does_not_pass(self):
        outcome = _outcome(**_statement(("collection", "5000.00", None)))
        assert outcome.status is RuleStatus.NOT_RUN

    def test_every_credit_placed_and_none_outside_the_trade_passes(self):
        outcome = _outcome(
            **_statement(
                ("customer payment", "100000.00", _read("customer payment", business=IN_THE_TRADE)),
                ("loan drawdown", "50000.00", _read("loan drawdown", Label.NOT_ENGAGED)),
            )
        )
        assert outcome.status is RuleStatus.PASSED


class TestOneIncomeSeenTwice:
    def test_the_amount_is_the_larger_source_never_the_sum(self):
        """The interest the books carry and the interest the bank received are
        one income, seen from two documents."""
        outcome = _outcome(
            books=_chart(other="30000.00"),
            **_statement(
                ("deposit interest", "25000.00", _read("deposit interest", business=OUTSIDE_THE_TRADE)),
            ),
        )
        assert outcome.amount_affected == D("30000.00")
        assert [record.amount for record in outcome.exceptions] == [D("30000.00"), D("25000.00")]


class TestTheIssue:
    def test_one_issue_with_no_tax_put_on_it(self):
        [flag] = [f for f in consolidate([_check(books=_chart(other="40000.00"))])]
        assert flag.definition.code == "EXEMPT-SUPPLIES"
        assert flag.amount_affected == D("40000.00")
        assert flag.vat_impact is None
        assert flag.conditional_vat is None

    def test_it_asks_and_cites_nothing(self):
        definition = DEFINITIONS_BY_CODE["EXEMPT-SUPPLIES"]
        assert definition.vat_impact_calculable is False
        assert definition.strategies
        for text in (definition.observation, definition.why_flagged, definition.recommended_step):
            assert "Art" not in text


# ------------------------------------------------------------- the auditor's word
def _book(rows: list[list]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Sheet1")
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


STATEMENT = _book(
    [
        ["Date", "Description", "Debit", "Credit", "Balance"],
        ["2025-01-05", "Deposit interest", None, 25000, 25000],
    ]
)


@pytest.mark.anyio
class TestTheAuditorSaysWhichBusiness:
    async def _key(self, client, case_id) -> str:
        await attach(client, case_id, "BANK_STATEMENT", "statement.xlsx", STATEMENT)
        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        return next(row["key"] for row in view["wordings"] if row["wording"] == "Deposit interest")

    async def test_it_is_stored_and_shown(self, client, case_id):
        key = await self._key(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/{quote(key, safe='')}/label",
            json={"label": "ENGAGES", "engaged_under": OUTSIDE_THE_TRADE},
        )
        assert response.status_code == 200, response.text
        assert response.json()["engaged_under"] == OUTSIDE_THE_TRADE

        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        [row] = [row for row in view["wordings"] if row["key"] == key]
        assert row["engaged_under"] == OUTSIDE_THE_TRADE
        assert row["engaged_under_label"]

    async def test_a_business_the_question_does_not_name_is_refused(self, client, case_id):
        key = await self._key(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/receipts/{quote(key, safe='')}/label",
            json={"label": "ENGAGES", "engaged_under": "SOMETHING_ELSE"},
        )
        assert response.status_code == 422

    async def test_a_line_moved_out_of_the_supplies_keeps_no_business(self, client, case_id):
        key = await self._key(client, case_id)
        url = f"/api/cases/{case_id}/investigation/receipts/{quote(key, safe='')}/label"
        await client.post(url, json={"label": "ENGAGES", "engaged_under": OUTSIDE_THE_TRADE})
        response = await client.post(url, json={"label": "NOT_ENGAGED", "excluded_under": OTHER_NON_SUPPLY})
        assert response.json()["engaged_under"] == ""


# ------------------------------------------------------------- the populations
@pytest.mark.anyio
class TestThePopulationsTheReadingsMake:
    """The deposits grouped for the auditor to decide about, by business."""

    async def _groups(self, session, readings):
        import uuid
        from datetime import date

        from app.domain.documents import DocumentKind
        from app.investigation import receipts_service
        from app.investigation.enums import DatasetKind, ParseStatus
        from app.investigation.models import BankLine, Dataset, ReceiptReading
        from app.models import AuditCase, CaseDocument, Taxpayer

        serial = uuid.uuid4().int % 100000
        taxpayer = Taxpayer(
            name=f"Outside the trade {serial}",
            tin=f"30066{serial:05d}",
            vat_number=f"30066{serial:05d}00003",
            contact_phone="+966500000006",
            contact_address="Riyadh",
            email=f"o{serial}@example.test",
        )
        session.add(taxpayer)
        await session.flush()
        case = AuditCase(
            case_number=f"VAT-2030-{serial:05d}",
            taxpayer_id=taxpayer.id,
            creation_reason="Deposits placed by business",
            tax_period_from=date(2024, 1, 1),
            tax_period_to=date(2024, 3, 31),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(case)
        await session.flush()
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.BANK_STATEMENT,
            filename="statement.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1024,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        dataset = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.BANK_STATEMENT,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
            row_count=len(readings),
        )
        session.add(dataset)
        await session.flush()
        for number, (wording, business) in enumerate(readings, start=1):
            session.add(
                BankLine(
                    dataset_id=dataset.id,
                    row_number=number,
                    transaction_date=date(2024, 1, number),
                    description=wording,
                    deposit_amount=D("1000.00"),
                )
            )
            session.add(
                ReceiptReading(
                    taxpayer_id=case.taxpayer_id,
                    question=RECEIPT_QUESTION_KEY,
                    fingerprint=fingerprint(wording),
                    wording=wording,
                    label=Label.ENGAGES.value,
                    reason="because",
                    engaged_under=business,
                    confirmed=True,
                )
            )
        await session.flush()
        return {group.key: group for group in await receipts_service.groups(session, case.id)}

    async def test_a_supply_outside_the_trade_is_a_population_of_its_own(self, session):
        from app.investigation.questions import SUPPLY_LABELS

        groups = await self._groups(session, [("deposit interest", OUTSIDE_THE_TRADE)])
        assert groups[OUTSIDE_THE_TRADE].label == SUPPLY_LABELS[OUTSIDE_THE_TRADE]

    async def test_one_placed_in_neither_is_the_population_it_always_was(self, session):
        """Not the unplaced Article 50 limb: that says something about a deposit
        no deposit can be."""
        from app.investigation.reading_groups import ENGAGED

        groups = await self._groups(session, [("customer payment", "")])
        assert set(groups) == {ENGAGED}
        assert "Article" not in groups[ENGAGED].label
