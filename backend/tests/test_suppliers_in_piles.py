"""Suppliers piled by what their own lines state, and a pile answered once.

Thirty suppliers are not thirty questions. Most of a purchase register is bought
at home and its lines say so the same way - VAT charged on every one, nothing in
a foreign currency, no country - and the reader proposes the same answer for
each. Asked to agree them one at a time, an auditor agrees the screen as it
stands, which is the review nobody did.

So they are piled, and every part of a pile is either a fact the lines state or
a reading already held. Nothing here decides where a supplier is: a stated
country is shown as stated and never read as home or abroad, because a list of
country names deciding it would be the word list the reading exists to replace.

Every case here is synthetic.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from .conftest import attach
from .test_which_suppliers_sell_from_abroad import CUSTOMS, REGISTER, _stand_in, book

BASE = "/api/cases/{case}/investigation/imports/suppliers"


def _line(number, supplier, *, country="", currency="SAR", net=1000, vat=150, said="Packing film"):
    return [number, datetime(2025, 1, 5), supplier, "", country, said, currency, net, vat, net + vat]


#: Three suppliers whose lines say the same thing, and four that each say
#: something else: a foreign currency, a country, a line with no VAT, and one the
#: reader will read differently from the three it otherwise resembles.
LINES = [
    _line("A-1", "Alpha Supplies", net=5000, vat=750),
    _line("A-2", "Alpha Supplies", net=3000, vat=450),
    _line("B-1", "Beta Trading", currency=""),
    _line("C-1", "Gamma Stores", net=2000, vat=300),
    _line("D-1", "Delta Imports", currency="USD", net=9000, vat=1350),
    _line("E-1", "Epsilon Works", country="KSA"),
    _line("F-1", "Zeta Industrial", net=4000, vat=0),
    _line("G-1", "Eta Machinery", net=7000, vat=1050),
]

PROPOSED = {
    "Alpha Supplies": ("NOT_IMPORTED_GOODS", "Charges VAT on every line."),
    "Beta Trading": ("NOT_IMPORTED_GOODS", "Charges VAT."),
    "Gamma Stores": ("NOT_IMPORTED_GOODS", "Charges VAT."),
    "Delta Imports": ("NOT_IMPORTED_GOODS", "Charges VAT, in dollars."),
    "Epsilon Works": ("NOT_IMPORTED_GOODS", "Charges VAT."),
    "Zeta Industrial": ("IMPORTED_GOODS", "No VAT charged."),
    "Eta Machinery": ("IMPORTED_GOODS", "Machinery."),
}


async def _read(client, case_id, monkeypatch, answers=PROPOSED) -> dict:
    from app.ai import agents

    monkeypatch.setattr(agents.ImportSupplierAgent, "run", _stand_in(answers))
    response = await client.post(f"{BASE.format(case=case_id)}/read")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def records(client, case_id) -> str:
    await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", book([REGISTER, *LINES]))
    declaration = ["7700412", "Importer", "SAR", datetime(2025, 1, 19), 0, 6825]
    await attach(client, case_id, "CUSTOMS_IMPORT", "imports.xlsx", book([CUSTOMS, declaration]))
    return case_id


def _names(view: dict, pile: dict) -> set[str]:
    by_key = {supplier["key"]: supplier["name"] for supplier in view["suppliers"]}
    return {by_key[key] for key in pile["suppliers"]}


def _pile_of(view: dict, name: str) -> dict:
    key = next(supplier["key"] for supplier in view["suppliers"] if supplier["name"] == name)
    return next(pile for pile in view["piles"] if key in pile["suppliers"])


@pytest.mark.asyncio
class TestWhatPutsSuppliersInOnePile:
    async def test_lines_saying_the_same_thing_and_one_proposal_make_one_pile(
        self, client, records, monkeypatch
    ):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        assert _names(view, pile) == {"Alpha Supplies", "Beta Trading", "Gamma Stores"}
        assert (pile["vat"], pile["label"], pile["confirmed"]) == ("ALL", "NOT_ENGAGED", False)
        assert pile["look_closer"] is False

    async def test_its_figures_are_the_lines_own(self, client, records, monkeypatch):
        pile = _pile_of(await _read(client, records, monkeypatch), "Alpha Supplies")
        assert (pile["lines"], pile["charging"]) == (4, 4)
        assert (pile["net"], pile["vat_charged"]) == ("11000.00", "1650.00")
        assert pile["largest"]["name"] == "Alpha Supplies"
        assert pile["local_currency_lines"] == 3, "the riyal stated on three lines, nothing on the fourth"

    async def test_largest_first_and_the_largest_pile_first(self, client, records, monkeypatch):
        view = await _read(client, records, monkeypatch)
        first = view["piles"][0]
        assert _names(view, first) == {"Alpha Supplies", "Beta Trading", "Gamma Stores"}
        assert first["suppliers"][0] == _pile_of(view, "Alpha Supplies")["suppliers"][0]


@pytest.mark.asyncio
class TestWhatPutsASupplierInAPileOfItsOwn:
    async def test_a_foreign_currency(self, client, records, monkeypatch):
        pile = _pile_of(await _read(client, records, monkeypatch), "Delta Imports")
        assert pile["foreign_currencies"] == [{"value": "USD", "lines": 1}]
        assert pile["look_closer"] is True

    async def test_a_country_shown_as_stated_and_never_read_as_home_or_abroad(
        self, client, records, monkeypatch
    ):
        pile = _pile_of(await _read(client, records, monkeypatch), "Epsilon Works")
        assert pile["countries"] == [{"value": "KSA", "lines": 1}]
        assert pile["look_closer"] is True

    async def test_a_line_charging_no_vat(self, client, records, monkeypatch):
        pile = _pile_of(await _read(client, records, monkeypatch), "Zeta Industrial")
        assert (pile["vat"], pile["look_closer"]) == ("NONE", True)

    async def test_a_proposal_its_lookalikes_were_not_given(self, client, records, monkeypatch):
        """Same lines, different reading: agreeing one pile must never agree two answers."""
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Eta Machinery")
        assert _names(view, pile) == {"Eta Machinery"}
        assert (pile["vat"], pile["label"], pile["look_closer"]) == ("ALL", "ENGAGES", False)

    async def test_nothing_read_yet_is_a_pile_of_its_own(self, client, records):
        view = (await client.get(BASE.format(case=records))).json()
        pile = _pile_of(view, "Alpha Supplies")
        assert pile["label"] == ""
        assert _names(view, pile) == {"Alpha Supplies", "Beta Trading", "Gamma Stores", "Eta Machinery"}


@pytest.mark.asyncio
class TestAPileAnsweredOnce:
    async def test_agreeing_it_agrees_every_supplier_in_it(self, client, records, monkeypatch):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        response = await client.post(f"{BASE.format(case=records)}/confirm", json={"keys": pile["suppliers"]})
        assert response.status_code == 200, response.text
        after = response.json()
        assert after["confirmed"] == 3

        settled = _pile_of(after, "Alpha Supplies")
        assert settled["confirmed"] is True
        assert after["piles"][-1]["confirmed"] is True, "agreed piles after the open ones"

    async def test_an_answer_of_the_auditors_own_is_recorded_for_each(self, client, records, monkeypatch):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        response = await client.post(
            f"{BASE.format(case=records)}/answers",
            json={"keys": pile["suppliers"], "label": "UNCLEAR", "reason": "Distributors; ask."},
        )
        assert response.status_code == 200, response.text
        after = response.json()
        assert after["changed"] == 3
        for supplier in after["suppliers"]:
            if supplier["key"] in pile["suppliers"]:
                assert (supplier["reading"]["label"], supplier["reading"]["confirmed"]) == ("UNCLEAR", True)

    async def test_answering_as_the_reader_did_agrees_rather_than_rewrites(
        self, client, records, monkeypatch
    ):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        response = await client.post(
            f"{BASE.format(case=records)}/answers",
            json={"keys": pile["suppliers"], "label": "NOT_ENGAGED"},
        )
        alpha = next(s for s in response.json()["suppliers"] if s["name"] == "Alpha Supplies")
        assert alpha["reading"] == {
            "label": "NOT_ENGAGED",
            "standing": "NOT_IMPORTED",
            "reason": "Charges VAT on every line.",
            "confirmed": True,
        }

    async def test_a_supplier_the_case_does_not_carry_stops_the_whole_answer(
        self, client, records, monkeypatch
    ):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        response = await client.post(
            f"{BASE.format(case=records)}/answers",
            json={"keys": [*pile["suppliers"], "nobody"], "label": "ENGAGES"},
        )
        assert response.status_code == 404
        after = (await client.get(BASE.format(case=records))).json()
        assert after["confirmed"] == 0, "nothing written for the suppliers that were on the case either"

    async def test_an_answer_that_is_not_one_of_the_three_is_refused(self, client, records, monkeypatch):
        view = await _read(client, records, monkeypatch)
        pile = _pile_of(view, "Alpha Supplies")
        for label in ("EXCLUDED", "AGREE", ""):
            response = await client.post(
                f"{BASE.format(case=records)}/answers", json={"keys": pile["suppliers"], "label": label}
            )
            assert response.status_code == 422
