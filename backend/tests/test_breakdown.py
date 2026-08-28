"""Opening a reconciliation figure, and what is honestly behind each one.

A difference an auditor cannot open is a difference they cannot work. The four
figures of a bridge are behind in four genuinely different ways, and the failure
worth preventing is flattening that: a residual dressed up with a list of
transactions reads as "here is the cause", when the whole meaning of the number
is that nobody has one.
"""

from __future__ import annotations

import pytest

from app.investigation.breakdown import BreakdownSource, Figure

pytestmark = pytest.mark.anyio


async def open_figure(client, case_id: str, kind: str, figure: str):
    response = await client.get(
        f"/api/cases/{case_id}/investigation/reconciliation/{kind}/{figure}"
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestDeclared:
    """One box on a form. There are no transactions behind an assertion."""

    async def test_it_lists_the_boxes_it_was_read_from(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "declared")
        assert found["source"] == BreakdownSource.BOXES.value
        assert found["boxes"], "the return's own boxes are all there is to show"

    async def test_it_lists_no_transactions(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "declared")
        assert found["lines"] == []

    async def test_it_says_why_there_are_none(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "declared")
        assert "no transactions behind a declared figure" in found["basis"]

    async def test_a_box_carries_both_its_net_and_its_vat(self, client, investigated):
        """A box whose VAT is not its net at the standard rate is worth seeing."""
        found = await open_figure(client, investigated, "OUTPUT_VAT", "declared")
        assert any(box["amount"] is not None and box["vat"] is not None for box in found["boxes"])


class TestReconstructed:
    """A sum over a population, so every line behind it can be listed."""

    async def test_it_lists_the_lines_it_summed(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        assert found["source"] == BreakdownSource.ROWS.value
        assert found["lines"]

    async def test_it_states_the_whole_population_not_just_the_listed_part(
        self, client, investigated
    ):
        """A capped list read as the whole population is how a total gets misread."""
        found = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        assert found["line_count"] >= len(found["lines"])
        assert found["line_total"] is not None

    async def test_the_lines_add_up_to_the_figure(self, client, investigated):
        from decimal import Decimal

        found = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        assert Decimal(found["line_total"]) == Decimal(found["amount"])

    async def test_the_largest_come_first(self, client, investigated):
        """Where a difference is usually found. Row order would hide it anywhere."""
        found = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        amounts = [abs(float(line["amount"])) for line in found["lines"]]
        assert amounts == sorted(amounts, reverse=True)

    async def test_each_line_carries_its_other_half(self, client, investigated):
        """A line that looks wrong is usually wrong in the net/VAT pair."""
        found = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        assert any(line["counterpart"] is not None for line in found["lines"])

    async def test_the_net_position_has_no_population_of_its_own(self, client, investigated):
        """It is output less input, so its lines are the lines of those two."""
        found = await open_figure(client, investigated, "NET_VAT", "reconstructed")
        assert found["source"] == BreakdownSource.DERIVED.value
        assert found["lines"] == []
        assert "Open either side" in found["basis"]

    async def test_the_base_and_the_tax_of_one_side_read_different_columns(
        self, client, investigated
    ):
        """A register line contributes its net to one bridge and its VAT to another."""
        base = await open_figure(client, investigated, "SALES", "reconstructed")
        tax = await open_figure(client, investigated, "OUTPUT_VAT", "reconstructed")
        assert base["amount"] != tax["amount"]
        assert base["line_count"] == tax["line_count"]


class TestExplained:
    async def test_it_lists_the_reconciling_items(self, client, investigated):
        found = await open_figure(client, investigated, "INPUT_VAT", "explained")
        assert found["source"] == BreakdownSource.ITEMS.value
        assert found["items"], "the demo case carries import VAT under the reverse charge"

    async def test_each_item_says_who_stood_behind_it(self, client, investigated):
        found = await open_figure(client, investigated, "INPUT_VAT", "explained")
        assert all(item["classified_by"] for item in found["items"])

    async def test_it_says_what_explained_is_for(self, client, investigated):
        """Not a judgement that the difference is fine - a cause that can be pointed at."""
        found = await open_figure(client, investigated, "INPUT_VAT", "explained")
        assert "compliant importer" in found["basis"]

    async def test_nothing_explained_says_so_rather_than_showing_an_empty_list(
        self, client, investigated
    ):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "explained")
        assert found["items"] == []
        assert "Nothing structural accounts" in found["basis"]


class TestUnexplained:
    """A residual. Nothing is behind it, and no interface can change that."""

    async def test_it_shows_the_arithmetic_that_produced_it(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "unexplained")
        assert found["source"] == BreakdownSource.RESIDUAL.value
        assert "declared less" in found["basis"]

    async def test_it_never_names_candidate_transactions(self, client, investigated):
        """Naming lines here would invent the cause the number exists to say nobody has."""
        found = await open_figure(client, investigated, "OUTPUT_VAT", "unexplained")
        assert found["lines"] == []
        assert found["items"] == []
        assert found["boxes"] == []

    async def test_it_says_that_is_deliberate(self, client, investigated):
        found = await open_figure(client, investigated, "OUTPUT_VAT", "unexplained")
        assert "needs evidence rather than analysis" in found["basis"]


class TestWhatCannotBeOpened:
    async def test_a_bridge_the_round_never_built_is_not_found(self, client, investigated):
        response = await client.get(
            f"/api/cases/{investigated}/investigation/reconciliation/PURCHASE/declared"
            "?round=99"
        )
        assert response.status_code == 404

    async def test_an_unknown_figure_is_rejected_rather_than_guessed(self, client, investigated):
        response = await client.get(
            f"/api/cases/{investigated}/investigation/reconciliation/SALES/whatever"
        )
        assert response.status_code == 422

    async def test_a_case_with_no_round_says_so(self, client, case_payload):
        created = (await client.post("/api/cases", json=case_payload)).json()
        response = await client.get(
            f"/api/cases/{created['id']}/investigation/reconciliation/SALES/declared"
        )
        assert response.status_code == 404
        assert "No investigation round" in response.json()["detail"]


class TestEveryFigureOfEveryBridgeOpens:
    """The screen offers four buttons on every level. None may be a dead end."""

    async def test_all_of_them_answer(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/reconciliation")).json()
        for entry in view["reconciliations"]:
            for figure in Figure:
                found = await open_figure(client, investigated, entry["kind"], figure.value)
                assert found["basis"], f"{entry['kind']}/{figure.value} explained nothing"
