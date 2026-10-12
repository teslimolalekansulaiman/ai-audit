"""A confirmed relationship is something to ask about, once, in words.

Case 7's relationships screen showed four comparisons the investigation had
proposed, and offered nothing to do with any of them but confirm or set aside.
Reading them turned up four more things wrong:

    the wording         a question naming "vat_charged", and a side reading
                        "where gl account code is Project cost including EPC /
                        CWIP" - the chart carries no codes, so the column the
                        spec calls a code holds each account's own words
    one gap twice       the input VAT account against the register's tax
                        column left exactly what "TB Input VAT vs. VAT Return
                        Input VAT" leaves, because the return states the
                        register's tax: asked from both, one gap is two items
                        in one letter
    the period          three of the four said a side lay outside the audit
                        period; the fourth did not, only because an undated
                        account sat on the same side as a register dated
                        wholly in another period
    where it goes       nothing said whether Investigation asked about the gap,
                        and nothing on the card could put it there

Constructed data throughout. Nothing here is any taxpayer's file.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.investigation.enums import (
    HypothesisState,
    ProbeOrigin,
    ProbeState,
    ReconciliationKind,
    SignalOrigin,
)
from app.investigation.models import CaseProbe, Hypothesis, Reconciliation
from app.investigation.recon_labels import BRIDGE_LABELS
from app.investigation.relationships import _shown, side_said
from app.probes import engine
from app.probes.spec import Probe

from .conftest import attach
from .spec_fixtures import account, case, row

D = Decimal

#: An account a chart exported without codes identifies by its own words.
NAMED = "Project cost including EPC / CWIP"

#: What a project capitalised, against the purchase files.
CAPITALISED = {
    "key": "project-cost",
    "title": "Project cost capitalised against all purchase files",
    "question": "Does the vat_charged on the register explain what the books capitalised?",
    "dataset": "TRIAL_BALANCE",
    "shape": "COMPARE",
    "measure": "closing_debit",
    "where": [{"field": "gl_account_code", "op": "eq", "value": NAMED}],
    "against": {
        "dataset": "PURCHASE_REGISTER",
        "measure": "amount_excl_vat",
        "plus": [{"dataset": "EXEMPT_PURCHASES", "measure": "amount_excl_vat"}],
    },
}


def _books(amount: str = "500000.00"):
    return [account(NAMED, "Project cost including EPC", debit=D(amount))]


def _documents(**more):
    return case(
        books=_books(),
        purchases=[row("P-1", amount_excl_vat=D("300000.00"), vat_charged=D("45000.00"))],
        exempt=[row("E-1", amount_excl_vat=D("50000.00"), vat_charged=D("0.00"))],
        **more,
    )


def _record(spec: dict, status: ProbeState = ProbeState.ACCEPTED) -> CaseProbe:
    return CaseProbe(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        key=spec["key"],
        title=spec["title"],
        question=spec.get("question", ""),
        rationale=spec.get("rationale", ""),
        origin=ProbeOrigin.MODEL_PROPOSED,
        status=status,
        spec=spec,
    )


def _card(
    spec=CAPITALISED, ctx=None, *, status=ProbeState.ACCEPTED, measured_in="round 1", has_round=True, **seen
):
    probe = Probe.from_json(spec)
    result = engine.execute(probe, ctx if ctx is not None else _documents())
    return _shown(
        _record(spec, status),
        probe,
        result,
        measured_in,
        comparisons=seen.get("comparisons", []),
        questions=seen.get("questions", []),
        titles=seen.get("titles", {}),
        has_round=has_round,
    )


# -------------------------------------------------------------------- the words
class TestASideReadsAsWhatItSums:
    def test_an_account_is_the_account_whatever_column_names_it(self):
        card = _card()
        assert card["this_side"] == f"Trial Balance: closing debit, account “{NAMED}”"
        assert "gl account code" not in card["this_side"]

    def test_every_document_on_a_side_is_named(self):
        card = _card()
        assert card["against"] == (
            "Purchase Register: amount excluding VAT; plus Exempt Purchases: amount excluding VAT"
        )

    def test_a_role_is_said_by_its_name(self):
        side = Probe.from_json(
            {
                **CAPITALISED,
                "where": [{"field": "account_role", "op": "eq", "value": "WORK_IN_PROGRESS"}],
            }
        ).own_side
        assert side_said(side) == (
            "Trial Balance: closing debit, accounts confirmed as Capital work in progress"
        )

    def test_a_credit_is_said_by_what_it_was_read_as(self):
        side = Probe.from_json(
            {
                "key": "financing",
                "title": "Financing",
                "dataset": "BANK_STATEMENT",
                "shape": "COMPARE",
                "measure": "deposit_amount",
                "where": [{"field": "read_as", "op": "eq", "value": "FINANCING"}],
                "against": {"dataset": "TRIAL_BALANCE", "measure": "period_credit"},
            }
        ).own_side
        assert side_said(side) == "Bank statement: deposit amount, credits read as financing"

    def test_the_file_s_own_words_are_quoted_and_figures_are_not(self):
        side = Probe.from_json(
            {
                **CAPITALISED,
                "dataset": "PURCHASE_REGISTER",
                "measure": "amount_excl_vat",
                "where": [
                    {"field": "supply_category", "op": "eq", "value": "Exempt"},
                    {"field": "vat_charged", "op": "gt", "value": "0"},
                ],
            }
        ).own_side
        assert side_said(side) == (
            "Purchase Register: amount excluding VAT, supply category is “Exempt” and VAT charged above 0"
        )

    def test_each_population_s_figure_is_named_as_the_side_names_it(self):
        """Two accounts from one trial balance used to read "trial balance: ...;
        trial balance: ..." under a side that had just named them."""
        spec = {
            **CAPITALISED,
            "plus": [
                {
                    "dataset": "TRIAL_BALANCE",
                    "measure": "closing_debit",
                    "where": [{"field": "gl_account_code", "op": "eq", "value": "Interest / CWIP"}],
                }
            ],
        }
        ctx = case(
            books=[*_books(), account("Interest / CWIP", "Interest", debit=D("20000.00"))],
            purchases=[row("P-1", amount_excl_vat=D("300000.00"))],
            exempt=[row("E-1", amount_excl_vat=D("50000.00"))],
        )
        assert _card(spec, ctx)["left_parts"] == (
            f"Trial Balance: closing debit, account “{NAMED}”: 500,000.00 (1 row); "
            "Trial Balance: closing debit, account “Interest / CWIP”: 20,000.00 (1 row)"
        )

    def test_a_column_named_in_the_question_is_said_in_words(self):
        assert "VAT charged on the register" in _card()["question"]
        assert "vat_charged" not in _card()["question"]


class TestWhatAnAskIsDraftedFrom:
    def test_both_sides_their_figures_and_the_gap(self):
        asked = _card()["asked_about"]
        assert asked.startswith("Project cost capitalised against all purchase files - 500,000.00")
        assert "against 350,000.00 (Purchase Register" in asked
        assert asked.endswith("a difference of 150,000.00")

    def test_the_accounts_concerned_as_the_file_names_them(self):
        assert _card()["references"] == [NAMED]

    def test_nothing_is_drafted_where_nothing_is_left(self):
        level = case(
            books=_books("350000.00"),
            purchases=[row("P-1", amount_excl_vat=D("300000.00"))],
            exempt=[row("E-1", amount_excl_vat=D("50000.00"))],
        )
        card = _card(ctx=level)
        assert card["asked_about"] == ""
        assert not card["askable"]
        assert not card["raisable"]


# ---------------------------------------------------------------- the gap twice
def _comparison(declared: str, reconstructed: str) -> Reconciliation:
    return Reconciliation(
        kind=ReconciliationKind.BOOKS_INPUT_VAT,
        label="stored label",
        declared=D(declared),
        reconstructed=D(reconstructed),
        unexplained=D(declared) - D(reconstructed),
    )


class TestOneGapIsAskedAboutOnce:
    def test_the_same_two_figures_are_the_comparison_s(self):
        card = _card(comparisons=[_comparison("350000.00", "500000.00")])
        assert card["same_as"]["label"] == BRIDGE_LABELS[ReconciliationKind.BOOKS_INPUT_VAT]
        assert card["same_as"]["side"] == "The books against the declaration"
        assert card["same_as"]["unexplained"] == "-150000.00"

    def test_whichever_way_round_they_stand(self):
        assert _card(comparisons=[_comparison("500000.00", "350000.00")])["same_as"] is not None

    def test_and_then_it_is_asked_from_the_comparison(self):
        card = _card(comparisons=[_comparison("350000.00", "500000.00")])
        assert not card["askable"]
        assert not card["raisable"]

    def test_the_same_gap_between_other_figures_is_not_the_same_measurement(self):
        """Two pairs of figures can leave one difference by coincidence."""
        card = _card(comparisons=[_comparison("1350000.00", "1500000.00")])
        assert card["same_as"] is None
        assert card["askable"]


# -------------------------------------------------------- where it goes from here
def _question(**fields) -> Hypothesis:
    defaults = dict(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        origin=SignalOrigin.AUDITOR_RAISED,
        signal_key="auditor:abc",
        signal_refs=[],
        signal_statement="A question somebody asked.",
        signal_detail={},
        statement="",
        prediction="",
        state=HypothesisState.PROPOSED,
        state_reason="",
        history=[],
        amount_at_stake=None,
        opened_round=1,
    )
    defaults.update(fields)
    return Hypothesis(**defaults)


class TestItSaysWhereInvestigationAsksAboutIt:
    def test_the_question_it_raised_by_its_key(self):
        card = _card(questions=[_question(signal_key="probe:project-cost")])
        assert card["raised"]["how"] == "raised"
        assert not card["raisable"], "it is asked already"

    def test_the_question_filed_under_its_reference(self):
        card = _card(questions=[_question(signal_refs=["probe:project-cost@r2"])])
        assert card["raised"]["how"] == "raised"

    def test_the_investigator_s_question_stating_its_figure(self):
        found = _question(
            origin=SignalOrigin.CASE_INVESTIGATION,
            signal_key="investigation:capex",
            statement="The books capitalised more than the purchases document.",
            amount_at_stake=D("150000.00"),
        )
        card = _card(questions=[found])
        assert card["raised"] == {
            "id": str(found.id),
            "statement": "The books capitalised more than the purchases document.",
            "state": "PROPOSED",
            "how": "figure",
        }

    def test_a_rule_s_question_of_the_same_size_is_not_this_one(self):
        other = _question(
            origin=SignalOrigin.DETERMINISTIC_EXCEPTION,
            signal_key="rule:PR-ONE-001",
            amount_at_stake=D("150000.00"),
        )
        assert _card(questions=[other])["raised"] is None

    def test_a_reference_in_the_question_is_said_by_name(self):
        found = _question(
            signal_key="probe:project-cost", signal_statement="Raised from probe:project-cost@r1."
        )
        card = _card(questions=[found], titles={"project-cost": CAPITALISED["title"]})
        assert card["raised"]["statement"] == f"Raised from “{CAPITALISED['title']}”."


class TestWhatTheCardOffers:
    def test_a_confirmed_gap_recorded_by_a_round(self):
        card = _card()
        assert card["askable"]
        assert card["raisable"]

    def test_a_proposal_is_confirmed_before_anything_is_asked(self):
        card = _card(status=ProbeState.PROPOSED, measured_in="now")
        assert not card["askable"]
        assert not card["raisable"]

    def test_confirmed_since_the_last_round_it_is_still_raised(self):
        """A case runs two rounds and no third: a relationship confirmed after
        the second is never recorded by one, and is still a gap to raise."""
        assert _card(measured_in="now")["raisable"]

    def test_before_any_round_it_is_asked_and_not_raised(self):
        """Investigation lists nothing before a round, so a question raised
        then would be filed where nobody can see it."""
        card = _card(measured_in="now", has_round=False)
        assert card["askable"]
        assert not card["raisable"]


# -------------------------------------------------------------------- the period
def _outside(**rows) -> dict:
    return {
        "key": "additions",
        "title": "Additions against purchases plus accruals",
        "dataset": "TRIAL_BALANCE",
        "shape": "COMPARE",
        "measure": "period_debit",
        "where": [{"field": "gl_account_code", "op": "eq", "value": NAMED}],
        "against": {
            "dataset": "PURCHASE_REGISTER",
            "measure": "amount_excl_vat",
            "plus": [
                {
                    "dataset": "TRIAL_BALANCE",
                    "measure": "period_credit",
                    "where": [{"field": "gl_account_code", "op": "eq", "value": "Accruals"}],
                }
            ],
        },
        **rows,
    }


class TestAnUndatedPopulationDoesNotHideAPeriod:
    def _ctx(self, *dates):
        return case(
            books=[*_books(), account("Accruals", "Accruals", credit=D("1000.00"))],
            purchases=[
                row(f"P-{n}", amount_excl_vat=D("300000.00"), invoice_date=when)
                for n, when in enumerate(dates)
            ],
        )

    def test_every_dated_row_in_another_period_is_said_with_the_undated_beside_it(self):
        result = engine.execute(Probe.from_json(_outside()), self._ctx(date(2024, 11, 2)))
        assert (
            "Every dated row on at least one side falls outside the audit period"
            in (result.metrics["period_warning"])
        )

    def test_a_dated_row_inside_the_period_is_this_period_s_side(self):
        result = engine.execute(Probe.from_json(_outside()), self._ctx(date(2024, 11, 2), date(2025, 2, 3)))
        assert "period_warning" not in result.metrics

    def test_nothing_dated_on_either_side_says_nothing_of_a_period(self):
        spec = {
            **_outside(),
            "against": {
                "dataset": "TRIAL_BALANCE",
                "measure": "period_credit",
                "where": [{"field": "gl_account_code", "op": "eq", "value": "Accruals"}],
            },
        }
        result = engine.execute(Probe.from_json(spec), self._ctx(date(2024, 11, 2)))
        assert "period_warning" not in result.metrics

    def test_a_side_wholly_dated_in_another_period_keeps_its_own_words(self):
        spec = {**_outside(), "against": {"dataset": "PURCHASE_REGISTER", "measure": "amount_excl_vat"}}
        result = engine.execute(Probe.from_json(spec), self._ctx(date(2024, 11, 2)))
        assert result.metrics["period_warning"].startswith("At least one side is entirely outside")


# ------------------------------------------------------------------ on the case
def _purchases() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Purchases"
    sheet.append(
        [
            "Invoice Number",
            "Invoice Date",
            "Supplier Name",
            "Supplier VAT Number",
            "Description",
            "Amount Excl VAT",
            "VAT Amount",
            "Total Incl VAT",
        ]
    )
    sheet.append(["P-1", date(2025, 2, 3), "Supplier 1", "300000000000003", "Steel", 2000, 300, 2300])
    sheet.append(["P-2", date(2025, 2, 9), "Supplier 2", "300000000000011", "Cement", 1000, 150, 1150])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


#: Net against tax on one register: a gap no comparison on the case measures.
NET_AGAINST_TAX = {
    "dataset": "PURCHASE_REGISTER",
    "shape": "COMPARE",
    "measure": "amount_excl_vat",
    "against": {"dataset": "PURCHASE_REGISTER", "measure": "vat_charged"},
}


@pytest.mark.anyio
class TestRaisedInInvestigationFromTheCard:
    async def _written(self, client, case_id) -> dict:
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", _purchases())
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships",
            json={"title": "Net against tax", "spec": NET_AGAINST_TAX},
        )
        assert response.status_code == 201, response.text
        return response.json()

    async def _card(self, client, case_id) -> dict:
        view = (await client.get(f"/api/cases/{case_id}/investigation/relationships")).json()
        [card] = view["relationships"]
        return card

    async def test_it_waits_for_a_round(self, client, case_id):
        written = await self._written(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships/{written['id']}/question"
        )
        assert response.status_code == 422
        assert "Run a round first" in response.text

    async def test_raised_once_and_then_pointed_at(self, client, case_id):
        written = await self._written(client, case_id)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

        card = await self._card(client, case_id)
        assert card["measured_in"] == "round 1"
        assert card["difference"] == "2550.0000"
        assert card["askable"] and card["raisable"]

        url = f"/api/cases/{case_id}/investigation/relationships/{written['id']}/question"
        raised = await client.post(url)
        assert raised.status_code == 201, raised.text

        card = await self._card(client, case_id)
        assert card["raised"]["id"] == raised.json()["id"]
        assert card["raised"]["how"] == "raised"
        assert not card["raisable"]

        questions = (await client.get(f"/api/cases/{case_id}/investigation/hypotheses?round=1")).json()
        [question] = [q for q in questions["hypotheses"] if q["id"] == raised.json()["id"]]
        assert f"probe:{written['key']}@r1" in question["signal_refs"]
        assert question["signal_statement"] == (
            "Net against tax: 3,000.00 against 450.00, leaving 2,550.00 between them."
        )

        again = await client.post(url)
        assert again.status_code == 422
        assert "already asks" in again.text

    async def test_confirmed_after_the_second_round(self, client, case_id):
        """Raised on the figure measured now, citing no round that never measured it."""
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", _purchases())
        rounds = f"/api/cases/{case_id}/investigation/rounds"
        assert (await client.post(rounds, json={"trigger": "INITIAL"})).status_code == 201
        assert (await client.post(rounds, json={"trigger": "ENHANCED"})).status_code == 201
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships",
            json={"title": "Net against tax", "spec": NET_AGAINST_TAX},
        )
        written = response.json()

        view = (await client.get(f"/api/cases/{case_id}/investigation/relationships")).json()
        assert view["rounds_left"] is False, "no round will record it, and the card must not promise one"
        [card] = view["relationships"]
        assert card["measured_in"] == "now"
        assert card["raisable"]

        url = f"/api/cases/{case_id}/investigation/relationships/{written['id']}/question"
        raised = await client.post(url)
        assert raised.status_code == 201, raised.text
        questions = (await client.get(f"/api/cases/{case_id}/investigation/hypotheses")).json()
        [question] = [q for q in questions["hypotheses"] if q["id"] == raised.json()["id"]]
        assert question["signal_refs"] == []
        assert question["signal_statement"].endswith("Measured on the documents as they stand.")

    async def test_a_relationship_the_case_does_not_hold(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/relationships/{uuid.uuid4()}/question"
        )
        assert response.status_code == 404
