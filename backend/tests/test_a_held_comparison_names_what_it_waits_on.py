"""A books comparison held for want of confirmed roles says which accounts, and what they would show.

It used to say one sentence on every case: no account on the trial balance has
been classified as anything this comparison reads. True each time, and no help
any time - eight comparisons on one screen carried it word for word, over a
chart whose tax account a model had already proposed as the input tax control.

Held stays held. Nothing an auditor confirmed is anything these comparisons
read, so nothing concludes. What changes is what is said beside it:

- the accounts proposed as something it reads are named with the proposal,
  because confirming them is the one click that runs it;
- where none is, the accounts still to be settled are named, because what it
  needs is among them or the chart has none of it;
- and the comparison is drawn once more on the roles as proposed, every figure
  labelled as resting on them, so the auditor deciding whether to confirm can
  see what confirming would show. Arithmetic is ours to do; deciding whether
  the proposals are right is theirs.
"""

from decimal import Decimal

import pytest

from app.domain.accounts import AccountRole
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_catalogue import Blocker
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal

#: A return reclaiming 1,500 of input tax and charging none.
RECLAIMED = vat_return(
    amounts={"standard_rated_sales": D("0.00"), "standard_rated_purchases": D("10000.00")},
    vats={"standard_rated_sales": D("0.00"), "standard_rated_purchases": D("1500.00")},
)


def _input_vat(books):
    results = run(case(returned=RECLAIMED, books=ledger(books)))
    return next(r for r in results if r.kind is ReconciliationKind.BOOKS_INPUT_VAT)


def _tax(debit="1200.00", **kwargs):
    """A tax account that only moved on the debit side, by 1,200 unless a test says."""
    return account("7700", "Tax", debit=D(debit), **kwargs)


def _loan(**kwargs):
    return account("2500", "QRV", credit=D("90000.00"), **kwargs)


class TestItNamesWhatItWaitsOn:
    def test_an_account_proposed_as_something_it_reads_is_named_with_the_proposal(self):
        found = _input_vat(
            [_tax(proposed=AccountRole.VAT_INPUT), _loan(proposed=AccountRole.LOANS_AND_BORROWINGS)]
        )
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.blocked.blocker is Blocker.MAPPING
        assert "7700 Tax, proposed as Input VAT control" in found.blocked.says
        assert "QRV" not in found.blocked.says, "an account proposed as a loan is not what this waits on"

    def test_where_nothing_is_proposed_the_accounts_to_settle_are_named(self):
        found = _input_vat([_tax(), _loan()])
        assert "Both its accounts are still to be settled: 7700 Tax; 2500 QRV" in found.blocked.says

    def test_a_long_chart_is_named_in_part_and_counted(self):
        chart = [account(f"6{n:03d}", f"Expense {n}", debit=D("1.00")) for n in range(9)]
        found = _input_vat(chart)
        assert (
            "6000 Expense 0; 6001 Expense 1; 6002 Expense 2; 6003 Expense 3; and 5 more" in found.blocked.says
        )


class TestItShowsWhatTheProposalsWouldGive:
    def test_the_figures_on_the_proposals_travel_beside_it_labelled(self):
        found = _input_vat(
            [_tax(proposed=AccountRole.VAT_INPUT), _loan(proposed=AccountRole.LOANS_AND_BORROWINGS)]
        )
        figures = found.bridge.position["on_proposed_roles"]
        assert figures["declared"] == "1500.00"
        assert figures["reconstructed"] == "1200.00"
        assert figures["difference"] == "300.00"
        assert figures["accounts"] == [{"reference": "7700 Tax", "role": "Input VAT control"}]
        assert "not yet confirmed" in figures["basis"]

    def test_and_nothing_on_the_record_reads_as_the_comparison_s_own(self):
        """Neither side is set on the result itself. A record whose figures were
        the proposals' would read, anywhere it was summed or quoted, as a
        difference the comparison had found."""
        found = _input_vat(
            [_tax(proposed=AccountRole.VAT_INPUT), _loan(proposed=AccountRole.LOANS_AND_BORROWINGS)]
        )
        assert found.bridge.declared is None and found.bridge.reconstructed is None
        assert found.bridge.unexplained is None
        assert found.rested_on == (), "drawing on a copy left a mark on what the result rested on"

    def test_what_no_proposal_places_is_carried_as_unplaced(self):
        """The books 100 above the return, beside 90,000 nobody placed: where it
        belongs decides which way the answer falls, and the figures say so."""
        found = _input_vat(
            [_tax("1600.00", proposed=AccountRole.VAT_INPUT), _loan(proposed=AccountRole.UNCLASSIFIED)]
        )
        figures = found.bridge.position["on_proposed_roles"]
        assert figures["difference"] == "-100.00"
        assert figures["unplaced"] == "90000.00"
        assert figures["concludes"] is False

    def test_confirming_the_proposals_gives_what_they_said_it_would(self):
        proposed = _input_vat(
            [_tax(proposed=AccountRole.VAT_INPUT), _loan(proposed=AccountRole.LOANS_AND_BORROWINGS)]
        )
        confirmed = _input_vat(
            [_tax(role=AccountRole.VAT_INPUT), _loan(role=AccountRole.LOANS_AND_BORROWINGS)]
        )
        assert confirmed.status is ReconciliationStatus.UNEXPLAINED
        assert (
            str(confirmed.bridge.unexplained) == proposed.bridge.position["on_proposed_roles"]["difference"]
        )

    def test_with_no_proposal_for_what_it_reads_there_is_nothing_to_show(self):
        found = _input_vat([_tax(proposed=AccountRole.EXPENSE_OPERATING), _loan()])
        assert found.bridge is None


# ------------------------------------------------- through a round, end to end
def _chart(rows) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "TB"
    sheet.append(["Account Code", "Account Name", "Debit", "Credit"])
    for row in rows:
        sheet.append(list(row))
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class TestTheChartIsReadBeforeTheChecks:
    """The bank's credit side is read before a round's checks so rule 22 can say
    what the proposals would show; the chart is read before them for the same
    reason. Read only when somebody opened the classification screen, a first
    round said "nothing proposed" over a chart nobody had been asked about."""

    @pytest.mark.anyio
    async def test_a_first_round_names_the_proposal_and_draws_on_it(self, client, case_id, pack, monkeypatch):
        from app.ai import agents

        from .conftest import attach

        async def _proposes(self, *, case_id, roles, accounts, declared):
            assert "7700 | Tax control" in accounts, "the chart was not what the reading was shown"
            return (
                '{"accounts": [{"code": "7700", "role": "VAT_INPUT", '
                '"reason": "Only the debit side moved."}]}'
            )

        monkeypatch.setattr(agents.AccountRoleAgent, "run", _proposes)
        await attach(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await attach(client, case_id, "TRIAL_BALANCE", "tb.xlsx", _chart([("7700", "Tax control", 1200, 0)]))

        base = f"/api/cases/{case_id}/investigation"
        response = await client.post(f"{base}/rounds", json={"trigger": "INITIAL"})
        assert response.status_code == 201, response.text
        view = (await client.get(f"{base}/reconciliation")).json()

        found = next(e for e in _entries(view) if e["kind"] == "BOOKS_INPUT_VAT")
        assert found["status"] == "NOT_COMPARABLE"
        assert "7700 Tax control, proposed as Input VAT control" in found["blocked_by"]
        assert found["position"]["on_proposed_roles"]["reconstructed"] == "1200.00"
        assert found["unexplained"] is None, "a figure on proposals was stored as the comparison's own"


def _entries(value):
    if isinstance(value, dict):
        if "kind" in value and "status" in value and "blocked_by" in value:
            yield value
        for item in value.values():
            yield from _entries(item)
    elif isinstance(value, list):
        for item in value:
            yield from _entries(item)
