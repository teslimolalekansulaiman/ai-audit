"""One account of a group, settled from its own row.

A group of accounts is approved in one action, and that is most of the work. The
rest is the account the auditor disagrees with - a cost variance filed with the
stock, a payable that is really what a customer owes - and until now the row
offered the four answers a finding takes: Confirm, Not a finding, Ask the
taxpayer, Could not determine. None of them said what the account is. "Confirm"
recorded an answer and confirmed no role, and putting the account in the right
group meant finding it again in a list further down the page.

So a row of the chart says what its account is classified as and whether anybody
confirmed it, and it is classified from there: confirmed at the role its reading
names, or named as another role - which is what moves it, because an account's
group is the group its role belongs to.
"""

import pytest

from app.domain.accounts import ROLES, AccountRole
from app.investigation import classification, reading_groups

from .test_a_group_of_accounts_is_settled_at_once import QUESTION, _case, _read, _with_chart


async def _groups(client, case_id) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/readings/TB/{QUESTION}/groups")
    assert response.status_code == 200, response.text
    return response.json()


def _row(body: dict, code: str) -> tuple[str, dict]:
    """The group an account sits under, and its row."""
    for group in body["groups"]:
        for member in group["members"]:
            if member["reference"] == code:
                return group["key"], member
    raise AssertionError(f"account {code} is under no group")


async def _name(client, case_id, code: str, role: str) -> None:
    """What the row's controls send: one account, one role."""
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents/account-roles",
        json={"choices": {code: role}},
    )
    assert response.status_code == 200, response.text


@pytest.fixture
async def chart(client, session):
    """Six accounts read and nobody's decision taken on any of them."""
    case = await _case(session, "VAT-2026-20101")
    await _with_chart(session, case)
    await _read(session, case)
    await session.commit()
    return case.id


@pytest.mark.asyncio
class TestTheRowSaysWhatTheAccountIs:
    async def test_each_account_carries_the_role_its_reading_names(self, client, chart):
        body = await _groups(client, chart)
        group, row = _row(body, "4000")
        assert group == classification.REVENUE
        assert row["role"] == AccountRole.REVENUE_TRADING.value
        assert row["role_confirmed"] is False

    async def test_an_account_nobody_placed_names_no_role(self, client, chart):
        group, row = _row(await _groups(client, chart), "1900")
        assert group == reading_groups.UNCLEAR
        assert row["role"] == ""
        assert row["role_confirmed"] is False


@pytest.mark.asyncio
class TestClassifyingOneAccount:
    async def test_confirming_the_role_its_reading_names_keeps_it_where_it_is(self, client, chart):
        await _name(client, chart, "4000", AccountRole.REVENUE_TRADING.value)

        body = await _groups(client, chart)
        group, row = _row(body, "4000")
        assert group == classification.REVENUE
        assert (row["role"], row["role_confirmed"]) == (AccountRole.REVENUE_TRADING.value, True)
        # The account beside it is untouched: one row, one decision.
        _, other = _row(body, "4900")
        assert other["role_confirmed"] is False

    async def test_naming_another_role_moves_it_to_that_roles_group(self, client, chart):
        """A payable no comparison reads, named as what customers owe."""
        assert _row(await _groups(client, chart), "2200")[0] == classification.NOT_COMPARED

        await _name(client, chart, "2200", AccountRole.RECEIVABLES.value)

        group, row = _row(await _groups(client, chart), "2200")
        assert group == classification.CUSTOMER_BALANCES
        assert (row["role"], row["role_confirmed"]) == (AccountRole.RECEIVABLES.value, True)

    async def test_an_account_nobody_placed_is_placed_from_its_row(self, client, chart):
        await _name(client, chart, "1900", AccountRole.VAT_INPUT.value)

        group, row = _row(await _groups(client, chart), "1900")
        assert group == classification.VAT_CONTROL
        assert (row["role"], row["role_confirmed"]) == (AccountRole.VAT_INPUT.value, True)

    async def test_a_role_set_on_one_row_is_what_the_rules_read(self, client, session, chart):
        from app.investigation.account_roles import confirmed_roles

        await _name(client, chart, "2200", AccountRole.RECEIVABLES.value)
        assert (await confirmed_roles(session, chart))["2200"] is AccountRole.RECEIVABLES


@pytest.mark.asyncio
class TestWhatThePickerOffers:
    async def test_every_role_once_and_not_unclassified(self, client, chart):
        offered = [choice["value"] for choice in (await _groups(client, chart))["roles"]]
        assert len(offered) == len(set(offered))
        assert AccountRole.UNCLASSIFIED.value not in offered
        assert set(offered) == {spec.value for spec in ROLES} - {AccountRole.UNCLASSIFIED.value}

    async def test_each_role_says_which_group_it_files_an_account_under(self, client, chart):
        for choice in (await _groups(client, chart))["roles"]:
            group = classification.grouping_of(AccountRole(choice["value"]))
            assert choice["group"] == group
            assert choice["group_label"] == classification.LABELS[group]

    async def test_the_roles_come_in_the_order_of_the_groups(self, client, chart):
        order = {grouping.key: index for index, grouping in enumerate(classification.GROUPINGS)}
        seen = [order[choice["group"]] for choice in (await _groups(client, chart))["roles"]]
        assert seen == sorted(seen)

    async def test_a_question_about_transactions_offers_no_roles(self, client, case_id):
        response = await client.get(f"/api/cases/{case_id}/investigation/readings/15/PR-BLK/groups")
        assert response.status_code == 200, response.text
        assert response.json()["roles"] == []
