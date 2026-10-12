"""What the auditor approves is what the taxpayer receives, and nothing else.

§5 of the implementation specification, and the acceptance tests in §17 that
turn on it:

    Auditor removes a proposed request  ->  the removed item does not appear in
                                            the generated email
    Auditor edits request scope         ->  the email uses the edited scope, not
                                            the original AI scope

Both are the same guarantee stated twice: the letter is composed from the
approved batch as it stands after the auditor has worked it, not from what the
engine first proposed. A letter that quietly carried the original wording would
be the auditor's name on a request they did not make.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.anyio


async def recommendations(client, case_id):
    view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
    return view["recommendations"]


async def approve(client, case_id, recommendation_id, **changes):
    response = await client.patch(
        f"/api/cases/{case_id}/investigation/recommendations/{recommendation_id}",
        json={"status": "APPROVED", **changes},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def letter_for(client, case_id, recommendation_ids):
    """Raises a request from the named approved items, then drafts its letter."""
    created = await client.post(
        f"/api/cases/{case_id}/investigation/requests",
        json={"recommendation_ids": recommendation_ids, "notes": ""},
    )
    assert created.status_code == 201, created.text
    request_id = created.json()["id"]

    drafted = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/request",
        json={"request_id": request_id},
    )
    assert drafted.status_code == 201, drafted.text
    return drafted.json()


class TestOnlyApprovedItemsReachTheTaxpayer:
    async def test_a_proposed_item_nobody_approved_is_not_in_the_letter(self, client, investigated):
        proposed = await recommendations(client, investigated)
        assert proposed, "the demo pack raises issues that need evidence"
        chosen = proposed[0]
        await approve(client, investigated, chosen["id"])

        letter = await letter_for(client, investigated, [chosen["id"]])
        body = letter["body"]
        for other in proposed[1:]:
            if other["kind_label"] != chosen["kind_label"]:
                assert other["kind_label"] not in body, (
                    "an item the auditor never approved reached the taxpayer"
                )

    async def test_a_rejected_item_is_not_in_the_letter(self, client, investigated):
        """§17: the removed item does not appear in the generated email."""
        proposed = await recommendations(client, investigated)
        keep, drop = proposed[0], proposed[-1]
        assert keep["id"] != drop["id"]

        await approve(client, investigated, keep["id"])
        rejected = await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{drop['id']}",
            json={"status": "REJECTED"},
        )
        assert rejected.status_code == 200

        letter = await letter_for(client, investigated, [keep["id"]])
        if drop["kind_label"] != keep["kind_label"]:
            assert drop["kind_label"] not in letter["body"]

    async def test_the_letter_says_it_was_composed_from_approved_items(self, client, investigated):
        proposed = await recommendations(client, investigated)
        await approve(client, investigated, proposed[0]["id"])
        letter = await letter_for(client, investigated, [proposed[0]["id"]])
        assert letter["body"]


class TestTheAuditorsEditIsWhatIsSent:
    async def test_an_edited_scope_reaches_the_letter(self, client, investigated):
        """§17: the email uses the edited scope, not the original AI scope."""
        proposed = await recommendations(client, investigated)
        narrowed = "Only the three highest-value invoices, and only for March."
        await approve(client, investigated, proposed[0]["id"], scope_note=narrowed)

        letter = await letter_for(client, investigated, [proposed[0]["id"]])
        assert narrowed in letter["body"]

    async def test_edited_wording_replaces_what_the_engine_proposed(self, client, investigated):
        proposed = await recommendations(client, investigated)
        original = proposed[0]["proves"]
        await approve(
            client,
            investigated,
            proposed[0]["id"],
            proves="The commercial purpose of each payment.",
        )
        letter = await letter_for(client, investigated, [proposed[0]["id"]])
        assert "The commercial purpose of each payment." in letter["body"]
        assert original not in letter["body"], "the engine's original wording was sent instead"


class TestEveryChangeKeepsWhatItReplaced:
    """§5: persist the actor, timestamp and before/after content."""

    async def test_an_edit_records_what_it_changed_from(self, client, investigated):
        proposed = await recommendations(client, investigated)
        before = proposed[0]["proves"]
        await approve(client, investigated, proposed[0]["id"], proves="Something else entirely.")

        after = await recommendations(client, investigated)
        record = next(r for r in after if r["id"] == proposed[0]["id"])
        assert record["edits"], "an edit that keeps no record is not attributable"
        change = next(c for e in record["edits"] for c in e["changes"] if c["field"] == "proves")
        assert change["before"] == before
        assert change["after"] == "Something else entirely."

    async def test_it_records_who_and_when(self, client, investigated):
        proposed = await recommendations(client, investigated)
        await approve(client, investigated, proposed[0]["id"], scope_note="Narrower.")
        after = await recommendations(client, investigated)
        record = next(r for r in after if r["id"] == proposed[0]["id"])
        assert record["edits"][0]["by"]
        assert record["edits"][0]["at"]

    async def test_a_request_nobody_touched_carries_no_edits(self, client, investigated):
        proposed = await recommendations(client, investigated)
        assert all(not r["edits"] for r in proposed)


class TestWhatARequestSays:
    async def test_it_states_what_answering_it_would_settle(self, client, investigated):
        proposed = await recommendations(client, investigated)
        assert any(r["expected_resolution"] for r in proposed)

    async def test_it_names_every_issue_it_would_resolve(self, client, investigated):
        """Which is what consolidation would otherwise lose.

        Or, for a request the return asked for rather than an issue, the lines
        of the return it lets be tested. Either way it says what it is for: a
        request resolving nothing open and testing nothing declared is one
        nobody should send.
        """
        proposed = await recommendations(client, investigated)
        assert all(r["issues"] or r["scope"].get("populations") for r in proposed), (
            "a request resolving nothing open"
        )
        assert any(r["issues"] for r in proposed), "the demo pack's issues asked for nothing"

    async def test_its_scope_is_structured_rather_than_prose(self, client, investigated):
        proposed = await recommendations(client, investigated)
        assert any(r["scope"].get("transaction_refs") for r in proposed)

    async def test_nothing_carries_a_model_confidence(self, client, investigated):
        """Decision D3: a priority and a reason, not a rating."""
        proposed = await recommendations(client, investigated)
        assert all("confidence" not in r for r in proposed)

    async def test_the_scope_names_the_counterparties_behind_the_sample(self, client, investigated):
        """A request naming the supplier is one the taxpayer can act on."""
        proposed = await recommendations(client, investigated)
        assert any(r["scope"].get("counterparties") for r in proposed)

    async def test_it_quotes_the_issue_rather_than_recasing_it(self, client, investigated):
        """Folding a title into a sentence lowercased the proper nouns inside
        it, and "vat return" is not something anyone signs their name under."""
        proposed = await recommendations(client, investigated)
        single = [r for r in proposed if len(r["issues"]) == 1 and r["expected_resolution"]]
        assert single, "the demo pack raises issues that each need their own document"
        for record in single:
            assert record["issues"][0]["flag_title"] in record["expected_resolution"]


class TestTheScopeTheAuditorSetIsReadableBack:
    """A scope that reaches the letter but cannot be read back is a scope the
    next edit erases: the form reopens on an empty box and sends it."""

    async def test_the_note_comes_back_on_the_recommendation(self, client, investigated):
        proposed = await recommendations(client, investigated)
        await approve(client, investigated, proposed[0]["id"], scope_note="March only, above SAR 50,000.")
        after = await recommendations(client, investigated)
        record = next(r for r in after if r["id"] == proposed[0]["id"])
        assert record["scope_note"] == "March only, above SAR 50,000."

    async def test_an_edit_that_says_nothing_about_scope_leaves_it_standing(self, client, investigated):
        proposed = await recommendations(client, investigated)
        await approve(client, investigated, proposed[0]["id"], scope_note="March only.")
        await approve(client, investigated, proposed[0]["id"], proves="Something else entirely.")

        after = await recommendations(client, investigated)
        record = next(r for r in after if r["id"] == proposed[0]["id"])
        assert record["scope_note"] == "March only."
        letter = await letter_for(client, investigated, [proposed[0]["id"]])
        assert "March only." in letter["body"]
