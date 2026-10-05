"""Every letter this platform writes, from the ask to the sent record.

The letters are the only thing on this platform the taxpayer ever sees. Each
one is composed on a different route, from a different source, and superseded
by a different filter - the request letter from a request's approved items, the
chase from the completeness comparison, a reminder from the response clock, the
findings letter from the finalized outcome - so the ways they could duplicate
each other are not the same ways, and testing one says nothing about the rest.

What this walks is the whole correspondence life of one case, in the order an
auditor does it, asserting after every step that the case file holds exactly
what it should:

    ask, ask, review done      one request, one draft
    draft again                a version, not a second letter
    send                       the draft becomes the record
    draft after sending        a new letter, the sent one untouched
    ask again, review done     a second request, its own letter
    chase                      one chase, superseded by the next
    reminder                   per rung, per request
    finalize, findings         one findings letter, superseded by the next
    send each                  one SENT row apiece

The invariant behind all of it, checked after every step rather than at the
end: **at most one live letter per thing being asked about**, and a letter the
taxpayer already has is never rewritten. A duplicate here is not cosmetic - it
is two emails to a taxpayer asking for the same register, or a findings letter
that exists twice with different figures and no way to tell which one was sent.
"""

from __future__ import annotations

from collections import Counter

import pytest

pytestmark = pytest.mark.anyio


async def letters(client, case_id: str) -> list[dict]:
    """Every letter on the case, as the correspondence screen reads them."""
    response = await client.get(f"/api/cases/{case_id}/investigation/correspondence")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def live(rows: list[dict]) -> list[dict]:
    """The letters still standing: not superseded, not yet sent."""
    return [row for row in rows if row["status"] == "DRAFT"]


def sent(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["status"] == "SENT"]


def holds(rows: list[dict], where: str) -> None:
    """No two live letters about the same thing, and no sent letter duplicated.

    The pair of checks that together mean "no duplicates". A live draft is
    identified by what it is a letter *about* - the request it asks for, or,
    for the letters that belong to no request, its kind and reminder rung. Two
    live drafts sharing that identity are two versions of one letter that both
    think they are current, which is the state an auditor cannot resolve: both
    say Draft, both look ready to send, and nothing on the screen says which.
    """
    identity = Counter((row["request_id"], row["kind"]) for row in live(rows))
    twice = {key: count for key, count in identity.items() if count > 1}
    assert not twice, f"{where}: two live drafts about the same thing - {twice}"

    # A letter that went out is a fact, and the same fact recorded twice means
    # the case file says the taxpayer was written to twice when they were not.
    posted = Counter((row["subject"], row["body"]) for row in sent(rows))
    repeated = {subject for (subject, _), count in posted.items() if count > 1}
    assert not repeated, f"{where}: the same letter recorded as sent twice - {repeated}"

    for row in sent(rows):
        assert row["sent_at"], f"{where}: {row['subject']} is SENT with no date on it"


async def ask_for_something(client, case_id: str, what: str) -> None:
    """One ask, from the control the auditor presses beside a finding."""
    response = await client.post(
        f"/api/cases/{case_id}/investigation/ask",
        json={
            "ask_kind": "DOCUMENT",
            "question": what,
            "document_kind": "TRIAL_BALANCE",
            "rationale": "Asked about: the sales reconciliation",
        },
    )
    assert response.status_code in (200, 201), response.text


async def finish_the_review(client, case_id: str) -> dict:
    """Presses done, over whatever is still undecided."""
    response = await client.post(
        f"/api/cases/{case_id}/investigation/review-complete",
        json={"even_though_undecided": True},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def record_as_sent(client, case_id: str, draft: dict) -> dict:
    """Sends the draft, the way the composer does: naming the draft it came from."""
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data={
            "subject": draft["subject"],
            "body": draft["body"],
            "recipient": "finance@taxpayer.example",
            "kind": draft["kind"],
            "draft_id": draft["id"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["correspondence"]


async def confirm_what_the_letter_asked_for(client, case_id: str, letter_id: str) -> None:
    """Confirms the platform's reading of a sent letter, so completeness can run.

    The comparison works from what an auditor has confirmed a letter asked for,
    never from the platform's own reading of it - so a chase composed before
    anybody confirmed anything would be composed from an unreviewed guess.
    That gate is the reason the chase has nothing to chase until this runs.
    """
    review = await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")
    assert review.status_code == 200, review.text
    letter = next((row for row in review.json() if row["correspondence_id"] == letter_id), None)
    if letter is None:
        return
    # Confirmed exactly as proposed. What the reading gets right is another
    # test's subject; here it only has to be settled so the chase has a basis.
    response = await client.post(
        f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter_id}/confirm",
        json={
            "items": [
                {
                    "what": item["what"],
                    "quote": item["quote"],
                    "document_kind": item["document_kind"],
                }
                for item in letter["proposed_items"]
            ],
            "confirmed_by": "Auditor",
        },
    )
    assert response.status_code == 200, response.text


async def clear_the_sign_off_gate(client, case_id: str) -> int:
    """Deals with every Critical, the way an auditor would, so sign-off can run.

    The demo pack is built with faults, so the rulebook raises Criticals and the
    gate refuses - correctly. Accepting each with a reason is the auditor's own
    route through it, and it keeps this test about the findings letter rather
    than about the gate, which has tests of its own.
    """
    log = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
    for found in log["blocking"]:
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={
                "status": "ACCEPTED",
                "owner": "Auditor",
                "note": "Reviewed with the taxpayer and accepted for this period.",
            },
        )
        assert response.status_code == 200, response.text
    return len(log["blocking"])


async def test_every_letter_from_the_ask_to_the_sent_record(client, investigated):
    case_id = investigated

    # ---------------------------------------------------- the opening request
    # Nothing written yet.
    assert not await letters(client, case_id), "a fresh case has written nothing"

    await ask_for_something(client, case_id, "The trial balance for the period.")
    await ask_for_something(client, case_id, "The general ledger for the sales accounts.")

    # Two asks, one letter. That is the whole point of holding them back.
    done = await finish_the_review(client, case_id)
    assert done["items_drafted"] == 2, done
    assert done["correspondence_id"], "finishing the review drafted nothing"

    rows = await letters(client, case_id)
    holds(rows, "after the review was finished")
    assert len(live(rows)) == 1, [row["kind"] for row in rows]
    first = live(rows)[0]
    assert first["kind"] == "INFORMATION_REQUEST", first["kind"]
    assert first["version"] == 1
    assert first["request_id"], "the request letter is not linked to its request"

    # Finishing again asks for nothing, because the request it drafted from has
    # left DRAFT. A second letter here would be the same eleven documents
    # requested twice.
    again = await finish_the_review(client, case_id)
    assert again["correspondence_id"] is None, again
    rows = await letters(client, case_id)
    holds(rows, "after finishing the review twice")
    assert len(live(rows)) == 1, "finishing twice wrote a second letter"

    # -------------------------------------------- drafting the same one twice
    redraft = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/request",
        json={"request_id": first["request_id"]},
    )
    assert redraft.status_code == 201, redraft.text
    rows = await letters(client, case_id)
    holds(rows, "after re-drafting the request letter")
    assert len(live(rows)) == 1, "re-drafting left two live letters"
    assert live(rows)[0]["version"] == 2, "a re-draft is a version, not a copy"
    superseded = [row for row in rows if row["status"] == "SUPERSEDED"]
    assert len(superseded) == 1, "the first draft was not superseded"

    # ------------------------------------------------------------ sending it
    current = live(rows)[0]
    record = await record_as_sent(client, case_id, current)
    assert record["id"] == current["id"], (
        "sending a draft must turn that draft into the record, not add a row beside it"
    )
    rows = await letters(client, case_id)
    holds(rows, "after sending the request letter")
    assert not live(rows), "a sent letter left a draft of itself behind"
    assert len(sent(rows)) == 1

    # A letter the taxpayer already has is never rewritten. Drafting again
    # produces a new one and leaves the sent record alone.
    after = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/request",
        json={"request_id": first["request_id"]},
    )
    assert after.status_code == 201, after.text
    rows = await letters(client, case_id)
    holds(rows, "after drafting again over a sent letter")
    assert len(sent(rows)) == 1, "the sent letter was superseded by a new draft"
    assert len(live(rows)) == 1

    # ------------------------------------------- a second, later request
    # Not a chase. The analysis turned out to need something nobody had a
    # reason to ask for when the first letter went out.
    await ask_for_something(client, case_id, "The fixed asset register.")
    second = await finish_the_review(client, case_id)
    assert second["correspondence_id"], "the second request drafted no letter"
    assert second["request_number"] != first["request_id"]

    rows = await letters(client, case_id)
    holds(rows, "after the second request")
    later = [row for row in live(rows) if row["kind"] == "ADDITIONAL_REQUEST"]
    assert len(later) == 1, [row["kind"] for row in live(rows)]
    assert later[0]["request_id"] != first["request_id"], (
        "the later request reused the first request's letter"
    )

    await record_as_sent(client, case_id, later[0])
    rows = await letters(client, case_id)
    holds(rows, "after sending the second request")
    assert len(sent(rows)) == 2


async def test_the_chase_and_the_reminders_do_not_multiply(client, investigated):
    """The two letters that chase, which are composed from different sources."""
    case_id = investigated
    await ask_for_something(client, case_id, "The trial balance for the period.")
    await finish_the_review(client, case_id)
    rows = await letters(client, case_id)
    opening = live(rows)[0]
    posted = await record_as_sent(client, case_id, opening)
    await confirm_what_the_letter_asked_for(client, case_id, posted["id"])

    # ------------------------------------------------------------- the chase
    chase = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
    # Nothing outstanding is a legitimate answer and not a failure; the rest of
    # this only means anything if something is.
    if chase.status_code != 201:
        assert chase.status_code == 409, chase.text
        pytest.skip("nothing is outstanding on this case, so there is nothing to chase")

    rows = await letters(client, case_id)
    holds(rows, "after the first chase")
    chases = [row for row in live(rows) if row["kind"] == "FOLLOW_UP_REQUEST"]
    assert len(chases) == 1

    # Chasing again supersedes the chase rather than adding one. What is
    # outstanding is one fact about the case, so there is one letter about it.
    again = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
    assert again.status_code == 201, again.text
    rows = await letters(client, case_id)
    holds(rows, "after chasing twice")
    chases = [row for row in live(rows) if row["kind"] == "FOLLOW_UP_REQUEST"]
    assert len(chases) == 1, "chasing twice left two live chase letters"
    assert chases[0]["version"] == 2

    await record_as_sent(client, case_id, chases[0])
    rows = await letters(client, case_id)
    holds(rows, "after sending the chase")


async def test_the_findings_letter_exists_once(client, investigated):
    """The last letter, and the only one whose figures an assessment rests on."""
    case_id = investigated

    early = await client.post(f"/api/cases/{case_id}/investigation/correspondence/findings", json={})
    assert early.status_code == 409, "the findings letter drafted before anything was finalized"

    assert await clear_the_sign_off_gate(client, case_id) > 0, "the pack raises Criticals"
    finalize = await client.post(
        f"/api/cases/{case_id}/investigation/outcome/finalize",
        json={"finalized_by": "Auditor", "acknowledge_warnings": True},
    )
    assert finalize.status_code in (200, 201), finalize.text

    drafted = await client.post(f"/api/cases/{case_id}/investigation/correspondence/findings", json={})
    assert drafted.status_code == 201, drafted.text
    rows = await letters(client, case_id)
    holds(rows, "after drafting the findings letter")
    found = [row for row in live(rows) if row["kind"] == "FINDINGS_COMMUNICATION"]
    assert len(found) == 1

    redrafted = await client.post(f"/api/cases/{case_id}/investigation/correspondence/findings", json={})
    assert redrafted.status_code == 201, redrafted.text
    rows = await letters(client, case_id)
    holds(rows, "after drafting the findings letter twice")
    found = [row for row in live(rows) if row["kind"] == "FINDINGS_COMMUNICATION"]
    assert len(found) == 1, "two live findings letters, with no way to tell which is the one"
    assert found[0]["version"] == 2

    record = await record_as_sent(client, case_id, found[0])
    assert record["id"] == found[0]["id"]
    rows = await letters(client, case_id)
    holds(rows, "after sending the findings letter")
    assert len(sent(rows)) == 1
    assert not live(rows)


async def test_recording_the_letter_is_what_sends_the_request(client, investigated):
    """The link that was missing, and everything downstream that reads it.

    The request carries the asks; the letter carries the request. Nothing said
    the ask had reached the taxpayer when the letter did, so the request sat at
    APPROVED however many letters went out - and the completeness comparison,
    the response clock and every reminder that hangs off it all read the
    request's state rather than the letter's.

    What that produced was not a missing feature but a false statement. An
    auditor who finished the review, sent the letter and recorded it pressed
    chase and was told "everything asked for on the record has arrived, and
    nothing came back short". Nothing had arrived. Nothing had been counted:
    the comparison does not count an unsent request's items, and no route in
    the product ever marked one sent - the only control that does is offered on
    a DRAFT request, and finishing the review moves it to APPROVED in the same
    act that drafts the letter.
    """
    case_id = investigated
    await ask_for_something(client, case_id, "The trial balance for the period.")
    await finish_the_review(client, case_id)

    def only_request(view: dict) -> dict:
        assert len(view["requests"]) == 1, view["requests"]
        return view["requests"][0]

    evidence = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
    before = only_request(evidence)
    assert before["status"] == "APPROVED", "the review left the request somewhere unexpected"
    assert not before["sent_at"]

    rows = await letters(client, case_id)
    posted = await record_as_sent(client, case_id, live(rows)[0])

    evidence = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
    after = only_request(evidence)
    assert after["status"] == "SENT", "recording the letter did not send the request it carries"
    assert after["sent_at"], "a sent request with no date leaves the response clock unable to run"
    assert after["sent_at"][:10] == posted["sent_at"][:10], (
        "the request was stamped with today rather than with when the letter went"
    )

    # And the thing that was actually broken: the comparison now counts it, so
    # the chase has something true to say.
    view = (await client.get(f"/api/cases/{case_id}/investigation/completeness")).json()
    assert view["basis"]["request_items"] == 1
    assert view["basis"]["request_items_not_sent"] == 0
    assert [item["state"] for item in view["asked"]] == ["MISSING"]

    chase = await client.post(f"/api/cases/{case_id}/investigation/completeness/follow-up", json={})
    assert chase.status_code == 201, (
        "the chase still refuses over a request the taxpayer has and has not answered"
    )


async def test_a_reminder_belongs_to_one_rung_on_one_request(client, investigated):
    """Reminders are per rung and per request, and a second draft of one is a version."""
    case_id = investigated
    await ask_for_something(client, case_id, "The trial balance for the period.")
    await finish_the_review(client, case_id)
    rows = await letters(client, case_id)
    opening = live(rows)[0]
    request_id = opening["request_id"]
    await record_as_sent(client, case_id, opening)

    first = await client.post(f"/api/cases/{case_id}/investigation/requests/{request_id}/reminder", json={})
    # Nothing is due until the standard says so, and that is a legitimate
    # answer rather than a failure - the point here is what happens when a
    # reminder *is* drafted, not when one falls due.
    if first.status_code != 201:
        assert first.status_code == 409, first.text
        pytest.skip("no reminder is due on this request yet")

    rows = await letters(client, case_id)
    holds(rows, "after the first reminder")
    reminders = [
        row for row in live(rows) if row["kind"] == "FOLLOW_UP_REQUEST" and row["request_id"] == request_id
    ]
    assert len(reminders) == 1

    again = await client.post(f"/api/cases/{case_id}/investigation/requests/{request_id}/reminder", json={})
    assert again.status_code == 201, again.text
    rows = await letters(client, case_id)
    holds(rows, "after drafting the same reminder twice")
    reminders = [
        row for row in live(rows) if row["kind"] == "FOLLOW_UP_REQUEST" and row["request_id"] == request_id
    ]
    assert len(reminders) == 1, "the same rung was drafted twice and both are live"
    assert reminders[0]["version"] == 2


async def test_the_same_ask_made_twice_appears_once_in_the_letter(client, investigated):
    """The duplicate the taxpayer actually sees.

    An auditor working down the findings meets the same missing register behind
    four of them and presses the same button on each - which is right, the ask
    belongs to every one of those findings. What came out the other end was a
    letter that said

        1. Trial Balance - The trial balance for the period.
        2. Trial Balance - Trial balance, all accounts.
        3. Trial Balance - The trial balance for the period.

    with 1 and 3 identical, word for word, and separated because the list was
    ordered by a random uuid. Nobody notices while adding them, and the
    taxpayer reads a request that repeats itself and asks which one we meant.

    Identical asks collapse; two *different* sentences about the same register
    stay two lines, because the words are the auditor's and folding them
    together would send a request neither of them made.
    """
    case_id = investigated
    await ask_for_something(client, case_id, "The trial balance for the period.")
    await ask_for_something(client, case_id, "The trial balance for the period.")
    # The same words with different spacing and case is the same ask.
    await ask_for_something(client, case_id, "  the Trial Balance for the period.  ")
    # A different question about the same register is a different ask.
    await ask_for_something(client, case_id, "Trial balance, all accounts.")

    done = await finish_the_review(client, case_id)
    assert done["items_drafted"] == 2, (
        f"the letter carries {done['items_drafted']} items where two were asked for"
    )

    rows = await letters(client, case_id)
    body = live(rows)[0]["body"]
    assert body.count("The trial balance for the period.") == 1, body
    assert body.count("Trial balance, all accounts.") == 1, body
