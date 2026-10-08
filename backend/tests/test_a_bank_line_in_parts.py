"""A bank line in parts.

A reading is about words, and rule 22 placed a credit by the reading of its
wording. One credit can be two things its words do not separate: a deposit
maturing comes back with its interest in one line, the principal the
taxpayer's own money returning and the interest consideration for a supply. No
reading of the wording could put that line on both sides of the comparison, so
it was read as unclear and stayed on neither - and the interest it carried
could not be compared, or asked about where the return declares no exempt
supply.

The auditor now divides such a line. The comparison places each part exactly as
it places a line, the ownership test on a claimed transfer included, and the
parts must add to the credit to the halala.
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from urllib.parse import quote

import pytest
from openpyxl import Workbook

from app.ai.criteria import Label
from app.investigation.enums import RuleStatus
from app.investigation.questions import (
    FINANCING,
    INTERNAL_TRANSFER,
    OUTSIDE_THE_TRADE,
    RECEIPT_QUESTION_KEY,
)
from app.investigation.receipts import Reading
from app.rules.recon_bridges import bank_receipts, bank_receipts_vs_return
from app.rules.registry import LinePart, all_rules, execute

from .conftest import attach
from .spec_fixtures import bank, bank_line, case, vat_return

D = Decimal
WORDING = "fixed deposit maturity"
LINE = "line-1"


def _reading(label: Label, *, under: str = "", business: str = "", account: str = "") -> Reading:
    return Reading(
        wording="",
        key="",
        label=label,
        reason="the auditor's division",
        account_reference=account,
        disqualifier=under,
        engaged_under=business,
        confirmed=True,
    )


def _ctx(*parts: tuple[str, Reading], amount: str = "1001250.00", accounts=()):
    """A statement of one credit, read as unclear, divided as the test says."""
    line = bank_line(row_id=LINE, description=WORDING, deposit_amount=D(amount), withdrawal_amount=None)
    unclear = Reading(wording=WORDING, key=WORDING, label=Label.UNCLEAR, reason="mixed", confirmed=True)
    return case(
        returned=vat_return(
            amounts={"total_sales": D("0.00"), "exempt_sales": D("0.00")},
            vats={"standard_rated_sales": D("0.00"), "standard_rated_purchases": D("150000.00")},
        ),
        statement=bank([line]),
        readings={RECEIPT_QUESTION_KEY: {WORDING: unclear}},
        parts={LINE: tuple(LinePart(D(amount), reading) for amount, reading in parts)} if parts else None,
        accounts=accounts,
    )


PRINCIPAL = ("1000000.00", _reading(Label.NOT_ENGAGED, under=FINANCING))
INTEREST = ("1250.00", _reading(Label.ENGAGES, business=OUTSIDE_THE_TRADE))


class TestALineReadAsUnclear:
    def test_stays_on_neither_side_until_it_is_divided(self):
        received = bank_receipts(_ctx())
        assert received.unplaced == D("1001250.00")
        assert received.comparable == D("0.00")

    def test_divided_each_part_goes_where_its_answer_says(self):
        received = bank_receipts(_ctx(PRINCIPAL, INTEREST))
        assert received.unplaced == D("0.00")
        assert received.comparable == D("1250.00")
        assert received.outside_the_trade == D("1250.00")
        assert received.excluded_total == D("1000000.00")
        assert received.divided_lines == 1

    def test_the_comparison_says_how_much_rests_on_a_division(self):
        bridge = bank_receipts_vs_return(_ctx(PRINCIPAL, INTEREST))
        assert "divided by the auditor" in bridge.reconstructed_source


class TestAPartIsPlacedAsALineIs:
    def test_a_transfer_from_an_account_nobody_established_stays_in(self):
        """The claim is no stronger for being split."""
        claimed = ("1000000.00", _reading(Label.NOT_ENGAGED, under=INTERNAL_TRANSFER, account="FD-0042"))
        received = bank_receipts(_ctx(claimed, INTEREST))
        assert received.unplaced == D("1000000.00")

    def test_and_comes_out_once_the_account_is_the_taxpayer_s(self):
        claimed = ("1000000.00", _reading(Label.NOT_ENGAGED, under=INTERNAL_TRANSFER, account="FD-0042"))
        received = bank_receipts(_ctx(claimed, INTEREST, accounts=("FD-0042",)))
        assert received.unplaced == D("0.00")
        assert received.excluded_total == D("1000000.00")

    def test_parts_that_no_longer_add_to_the_credit_are_not_an_answer_about_it(self):
        received = bank_receipts(_ctx(("999.00", PRINCIPAL[1]), INTEREST))
        assert received.divided_lines == 0
        assert received.unplaced == D("1001250.00")


def _exempt(ctx):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == "EV-EXM-001"])]
    return found


class TestWhatTheDivisionLetsBeAsked:
    def test_the_interest_reaches_the_question_about_exempt_supplies(self):
        found = _exempt(_ctx(PRINCIPAL, INTEREST))
        assert found.status is RuleStatus.WARNING
        assert found.amount_affected == D("1250.00")

    def test_undivided_it_could_not_be(self):
        found = _exempt(_ctx())
        assert found.status is RuleStatus.NOT_RUN


# ------------------------------------------------------------- the auditor's division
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
        ["2025-01-05", "Fixed deposit maturity", None, 1001250, 1001250],
        ["2025-02-05", "Fixed deposit maturity", None, 500625, 1501875],
    ]
)


@pytest.mark.anyio
class TestTheAuditorDividesALine:
    async def _lines(self, client, case_id) -> tuple[str, list[dict]]:
        await attach(client, case_id, "BANK_STATEMENT", "statement.xlsx", STATEMENT)
        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        [key] = [row["key"] for row in view["wordings"]]
        url = f"/api/cases/{case_id}/investigation/receipts/{quote(key, safe='')}/lines"
        return key, (await client.get(url)).json()["lines"]

    async def test_each_credit_carrying_the_wording_is_listed(self, client, case_id):
        _, lines = await self._lines(client, case_id)
        assert [line["amount"] for line in lines] == ["1001250.00", "500625.00"]
        assert all(line["parts"] == [] for line in lines)

    async def test_a_division_adding_to_the_credit_is_kept(self, client, case_id):
        key, lines = await self._lines(client, case_id)
        url = f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts"
        response = await client.put(
            url,
            json={
                "parts": [
                    {"amount": "1000000.00", "label": "NOT_ENGAGED", "excluded_under": FINANCING},
                    {"amount": "1250.00", "label": "ENGAGES", "engaged_under": OUTSIDE_THE_TRADE},
                ]
            },
        )
        assert response.status_code == 200, response.text
        assert [part["amount"] for part in response.json()["parts"]] == ["1000000.00", "1250.00"]

        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        [row] = view["wordings"]
        assert row["divided_lines"] == 1

        cleared = await client.delete(url)
        assert cleared.json() == {"cleared": True}
        view = (await client.get(f"/api/cases/{case_id}/investigation/receipts")).json()
        assert view["wordings"][0]["divided_lines"] == 0

    async def test_parts_that_do_not_add_to_the_credit_are_refused_in_words(self, client, case_id):
        _, lines = await self._lines(client, case_id)
        response = await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts",
            json={"parts": [{"amount": "1000000.00", "label": "NOT_ENGAGED", "excluded_under": FINANCING}]},
        )
        assert response.status_code == 422
        assert "1,001,250.00" in response.text

    async def test_an_answer_the_question_does_not_state_is_refused(self, client, case_id):
        _, lines = await self._lines(client, case_id)
        response = await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts",
            json={
                "parts": [
                    {"amount": "1000000.00", "label": "NOT_ENGAGED", "excluded_under": "LOAN_REPAID"},
                    {"amount": "1250.00", "label": "ENGAGES"},
                ]
            },
        )
        assert response.status_code == 422

    async def test_a_fraction_of_a_halala_is_not_an_amount(self, client, case_id):
        _, lines = await self._lines(client, case_id)
        response = await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts",
            json={
                "parts": [
                    {"amount": "1000000.005", "label": "NOT_ENGAGED", "excluded_under": FINANCING},
                    {"amount": "1249.995", "label": "ENGAGES"},
                ]
            },
        )
        assert response.status_code == 422

    async def test_a_line_on_no_statement_of_this_case_is_not_found(self, client, case_id):
        import uuid

        response = await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{uuid.uuid4()}/parts",
            json={"parts": [{"amount": "1.00", "label": "ENGAGES"}]},
        )
        assert response.status_code == 404

    async def test_the_round_reads_the_division(self, client, case_id):
        """What the screen keeps is what the comparison is built from."""
        from app.db import SessionLocal
        from app.investigation.orchestrator import build_rule_context

        _, lines = await self._lines(client, case_id)
        await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts",
            json={
                "parts": [
                    {"amount": "1000000.00", "label": "NOT_ENGAGED", "excluded_under": FINANCING},
                    {"amount": "1250.00", "label": "ENGAGES", "engaged_under": OUTSIDE_THE_TRADE},
                ]
            },
        )
        import uuid

        async with SessionLocal() as session:
            ctx = await build_rule_context(session, uuid.UUID(case_id))
        received = bank_receipts(ctx)
        assert received.divided_lines == 1
        assert received.outside_the_trade == D("1250.00")

    async def test_the_populations_hold_a_divided_line_part_by_part(self, client, case_id):
        """A heading holding the whole line under its wording's reading would
        say something about it the auditor has said is not true."""
        import uuid

        from app.db import SessionLocal
        from app.investigation import receipts_service

        _, lines = await self._lines(client, case_id)
        await client.put(
            f"/api/cases/{case_id}/investigation/receipts/lines/{lines[0]['row_id']}/parts",
            json={
                "parts": [
                    {"amount": "1000000.00", "label": "NOT_ENGAGED", "excluded_under": FINANCING},
                    {"amount": "1250.00", "label": "ENGAGES", "engaged_under": OUTSIDE_THE_TRADE},
                ]
            },
        )
        async with SessionLocal() as session:
            found = await receipts_service.groups(session, uuid.UUID(case_id))
        groups = {group.key: group for group in found}
        assert [member.amount for member in groups[FINANCING].members] == [D("1000000.00")]
        assert [member.amount for member in groups[OUTSIDE_THE_TRADE].members] == [D("1250.00")]
        assert "part 2 of 2" in groups[OUTSIDE_THE_TRADE].members[0].reference
