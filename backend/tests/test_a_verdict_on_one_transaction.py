"""Working a population row by row, beside approving it whole.

A group of twelve is two different jobs depending on the group. Twelve catering
lines carrying one description are one argument and get one answer; twelve under
"private or non-business" are twelve arguments, and the seventh is the one with
a contract behind it.

Until now the screen could do the first and half of the second. A row could be
taken out of the decision with a reason, or moved to another group, and that was
the whole vocabulary - so "I looked and it is fine", "I looked and I need the
taxpayer's answer" and "I looked and I still cannot tell" all came out as one
exclusion, and the group could not say which of its rows anybody had worked.

What is locked in here is that the two ways of working do not fight, and that
the four answers stay four. In particular the one that is easiest to lose:

**The auditor's "could not determine" is not the reading's.** The reading's is a
description that does not say enough, and it is work nobody has started. This
one is somebody who read the description, the amount and the counterparty and
still could not settle it, which is work finished that now needs a letter. They
are counted apart, and a screen adding them together would report a case as
further along than it is.
"""

import pytest

from app.investigation.enums import VERDICTS_OUT, RowVerdict
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY

pytestmark = pytest.mark.usefixtures("clean_tables")

QUESTION = DEDUCTIBILITY_QUESTION_KEY


async def _groups(client, case_id) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/readings/15/{QUESTION}/groups")
    assert response.status_code == 200, response.text
    return response.json()["groups"]


async def _a_group_with_rows(client, case_id) -> dict:
    groups = await _groups(client, case_id)
    found = next((g for g in groups if g["members"] and g["members"][0]["row_id"]), None)
    assert found is not None, "the pack's purchase register produces at least one grouped row"
    return found


async def _decide(client, case_id, row_id: str, verdict: str, reason: str = ""):
    return await client.post(
        f"/api/cases/{case_id}/investigation/readings/15/{QUESTION}/rows/{row_id}/override",
        json={"action": "DECIDE", "verdict": verdict, "reason": reason},
    )


class TestOneRowAtATime:
    async def test_a_verdict_is_recorded_against_the_transaction(self, client, investigated):
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        response = await _decide(client, investigated, row["row_id"], "CONFIRMED")
        assert response.status_code == 200, response.text

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        decided = next(m for m in after["members"] if m["row_id"] == row["row_id"])
        assert decided["verdict"] == "CONFIRMED"

    async def test_confirming_keeps_the_row_in_the_finding(self, client, investigated):
        """The one verdict of four that does. A confirmed row is exactly what
        the group's decision is about, so it stays selected and stays in the
        figure beside the heading."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        await _decide(client, investigated, row["row_id"], "CONFIRMED")

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        assert after["selected"] == group["selected"]
        assert after["excluded"] == group["excluded"]

    @pytest.mark.parametrize("verdict", sorted(v.value for v in VERDICTS_OUT))
    async def test_the_other_three_take_it_out_of_the_finding(self, client, investigated, verdict):
        """Cleared, parked on the taxpayer, or still unsettled - none of them is
        a row a finding is raised over. They leave the selection and the money
        the same way an exclusion does, and the verdict says which it was."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        await _decide(client, investigated, row["row_id"], verdict)

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        decided = next(m for m in after["members"] if m["row_id"] == row["row_id"])
        assert decided["verdict"] == verdict
        assert decided["excluded_by_auditor"] is True
        assert after["selected"] == group["selected"] - 1

    async def test_a_decision_needs_no_typed_reason(self, client, investigated):
        """Twelve rows is twelve sentences nobody would write. The verdict is
        the account, and it is what goes on the record beside the row."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        response = await _decide(client, investigated, row["row_id"], "NOT_A_FINDING")
        assert response.status_code == 200, response.text

    async def test_a_row_can_be_reopened(self, client, investigated):
        """A bulk approval does not lock the transactions under it, and neither
        does a row decision. The second answer is the auditor's current one."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        await _decide(client, investigated, row["row_id"], "NOT_A_FINDING")
        cleared = await client.delete(
            f"/api/cases/{investigated}/investigation/readings/15/{QUESTION}/rows/{row['row_id']}/override"
        )
        assert cleared.status_code == 200, cleared.text

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        back = next(m for m in after["members"] if m["row_id"] == row["row_id"])
        assert back["verdict"] == ""
        assert back["excluded_by_auditor"] is False


class TestTheGroupSaysWhatHasBeenDecided:
    async def test_the_tally_counts_only_what_somebody_answered(self, client, investigated):
        """A row nobody reached is absent rather than counted. The group
        already says how many transactions it holds, and a residual reached by
        subtraction cannot be mistaken for an answer the way a heading reading
        "4 undecided" can."""
        group = await _a_group_with_rows(client, investigated)
        assert group["tally"] == {}
        assert group["answered"] == 0

        await _decide(client, investigated, group["members"][0]["row_id"], "CONFIRMED")
        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        assert after["tally"] == {"CONFIRMED": 1}
        assert after["answered"] == 1

    async def test_two_verdicts_on_one_group_are_counted_apart(self, client, investigated):
        group = next(
            g
            for g in await _groups(client, investigated)
            if len([m for m in g["members"] if m["row_id"]]) >= 2
        )
        rows = [m for m in group["members"] if m["row_id"]][:2]
        await _decide(client, investigated, rows[0]["row_id"], "CONFIRMED")
        await _decide(client, investigated, rows[1]["row_id"], "UNDETERMINED")

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        assert after["tally"] == {"CONFIRMED": 1, "UNDETERMINED": 1}
        assert after["answered"] == 2

    async def test_the_auditors_undetermined_is_not_the_readings(self, client, investigated):
        """The distinction the whole verdict exists for. A row the auditor could
        not settle stays in the group the reading put it in, carrying its own
        answer - it does not migrate into the population the reading could not
        classify, because the two are different states of the same case."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        await _decide(client, investigated, row["row_id"], "UNDETERMINED")

        groups = await _groups(client, investigated)
        still = next(g for g in groups if g["key"] == group["key"])
        assert any(m["row_id"] == row["row_id"] for m in still["members"])

        unclear = next((g for g in groups if g["key"] == "UNCLEAR"), None)
        if unclear is not None:
            assert not any(m["row_id"] == row["row_id"] for m in unclear["members"])


class TestTheTwoActsAreKeptApart:
    async def test_a_decision_has_to_say_what_was_decided(self, client, investigated):
        group = await _a_group_with_rows(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{QUESTION}"
            f"/rows/{group['members'][0]['row_id']}/override",
            json={"action": "DECIDE", "reason": "looked at it"},
        )
        assert response.status_code == 422
        assert "what was decided" in response.json()["detail"]

    async def test_an_exclusion_may_not_carry_a_verdict(self, client, investigated):
        """Two answers to one row, of which the store would keep one. Refused
        rather than silently resolved: excluding says which decision the row
        belongs to and deciding says what the transaction is, and a caller
        sending both has not decided which it means."""
        group = await _a_group_with_rows(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{QUESTION}"
            f"/rows/{group['members'][0]['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "contract held", "verdict": "CONFIRMED"},
        )
        assert response.status_code == 422
        assert "verdict belongs to a decision" in response.json()["detail"]

    async def test_an_exclusion_still_needs_its_reason(self, client, investigated):
        group = await _a_group_with_rows(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{QUESTION}"
            f"/rows/{group['members'][0]['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "  "},
        )
        assert response.status_code == 422
        assert "needs a reason" in response.json()["detail"]

    async def test_taking_a_row_out_withdraws_any_verdict_on_it(self, client, investigated):
        """An auditor who answered a row and then simply took it out of this
        decision has withdrawn the answer. A verdict surviving that would keep
        reporting a judgement nobody currently holds."""
        group = await _a_group_with_rows(client, investigated)
        row = group["members"][0]
        await _decide(client, investigated, row["row_id"], "CONFIRMED")
        await client.post(
            f"/api/cases/{investigated}/investigation/readings/15/{QUESTION}/rows/{row['row_id']}/override",
            json={"action": "EXCLUDE", "reason": "not part of this decision"},
        )

        after = next(g for g in await _groups(client, investigated) if g["key"] == group["key"])
        taken = next(m for m in after["members"] if m["row_id"] == row["row_id"])
        assert taken["verdict"] == ""
        assert taken["excluded_by_auditor"] is True


class TestTheVocabulary:
    def test_only_confirming_keeps_a_row_in(self):
        assert RowVerdict.CONFIRMED not in VERDICTS_OUT
        assert VERDICTS_OUT == {
            RowVerdict.NOT_A_FINDING,
            RowVerdict.ASK_TAXPAYER,
            RowVerdict.UNDETERMINED,
        }
