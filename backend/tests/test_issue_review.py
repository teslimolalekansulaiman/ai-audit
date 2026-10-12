"""Four actions on an issue, and the letter the finished review produces.

The gap this closes was a split between two screens. The auditor decided
"finding" or "not a finding" on the issue panel and asked for evidence on a
different tab, so the ask was never connected to the decision it was meant to
unblock - and REQUEST_MORE_EVIDENCE, which the API has always accepted, had no
button anywhere.

Three properties are what the tests are actually about.

An ask is *held*, not sent. An auditor working down twenty issues would
otherwise send twenty letters and the taxpayer would answer none of them.

An asked-about issue is neither confirmed nor dismissed. It is waiting on
somebody else, and EVIDENCE_REQUIRED is the state that says so.

And the review-complete step refuses on a partial review. That refusal is the
whole feature: a letter drafted after seventeen of twenty-one decisions carries
whatever asks happen to exist and reads to the taxpayer exactly like one written
after a full pass.
"""


async def _first_flag(client, case_id: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/flags")
    assert response.status_code == 200, response.text
    flags = response.json()["flags"]
    assert flags, "the pack is meant to raise issues"
    return flags[0]


async def _decide_all(client, case_id: str, *, skip: int = 0) -> list[dict]:
    """Records "not a finding" on every issue but the first `skip` of them."""
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    for flag in flags[skip:]:
        response = await client.post(
            f"/api/cases/{case_id}/investigation/flags/{flag['flag_id']}/decision",
            json={"decision": "ACCEPT_EXPLANATION", "rationale": "Reviewed and accepted."},
        )
        assert response.status_code == 201, response.text
    return flags


class TestAskingAboutOneIssue:
    async def test_the_records_the_screen_named_are_carried_on_the_item(self, client, investigated):
        """The draft named the invoices in prose and the item it became carried
        none, so the letter went out with "SI-0041, SI-0042 and 6 more" in a
        sentence and no list for the reply to be matched against."""
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.investigation.models import RequestItem

        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={
                "ask_kind": "DOCUMENT",
                "document_kind": "SALES_INVOICE",
                "question": "The sales invoices behind the zero-rated lines.",
                "references": ["SI-0041", " SI-0042 ", "SI-0041", ""],
                "period_from": "2025-10-01",
                "period_to": "2025-12-31",
            },
        )
        assert response.status_code == 201, response.text

        async with SessionLocal() as session:
            item = await session.scalar(
                select(RequestItem).where(
                    RequestItem.description == "The sales invoices behind the zero-rated lines."
                )
            )
        assert item is not None
        assert item.transaction_refs == ["SI-0041", "SI-0042"]
        assert str(item.period_from) == "2025-10-01"
        assert str(item.period_to) == "2025-12-31"

    async def test_the_same_ask_pressed_again_adds_its_records_to_the_one_item(self, client, investigated):
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.investigation.models import RequestItem

        flag = await _first_flag(client, investigated)
        for references in (["SI-0041"], ["SI-0042"]):
            response = await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
                json={
                    "ask_kind": "DOCUMENT",
                    "document_kind": "SALES_INVOICE",
                    "question": "The invoices behind March.",
                    "references": references,
                },
            )
            assert response.status_code == 201, response.text

        async with SessionLocal() as session:
            count = await session.scalar(
                select(func.count(RequestItem.id)).where(
                    RequestItem.description == "The invoices behind March."
                )
            )
            item = await session.scalar(
                select(RequestItem).where(RequestItem.description == "The invoices behind March.")
            )
        assert count == 1
        assert item.transaction_refs == ["SI-0041", "SI-0042"]

    async def test_a_question_is_recorded_without_naming_a_document(self, client, investigated):
        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={
                "ask_kind": "INFORMATION",
                "question": "What were the six credit notes issued in March for?",
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["ask_kind"] == "INFORMATION"
        assert body["document_kind"] is None
        assert body["pending_items"] == 1

    async def test_a_document_ask_has_to_name_the_document(self, client, investigated):
        """Refused rather than defaulted. A document kind guessed here is a file
        put into the matching pass that nobody asked the taxpayer for."""
        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={"ask_kind": "DOCUMENT", "question": "The statements for July to September."},
        )
        assert response.status_code == 422
        assert "which document" in response.json()["detail"]

    async def test_a_question_carrying_a_document_kind_is_refused(self, client, investigated):
        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={
                "ask_kind": "INFORMATION",
                "question": "Why does the register stop in July?",
                "document_kind": "BANK_STATEMENT",
            },
        )
        assert response.status_code == 422

    async def test_an_empty_ask_is_refused(self, client, investigated):
        """It would reach the taxpayer as a blank numbered line."""
        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={"ask_kind": "INFORMATION", "question": "   "},
        )
        assert response.status_code == 422

    async def test_asking_parks_the_issue_rather_than_settling_it(self, client, investigated):
        """Neither confirmed nor dismissed: waiting on somebody else."""
        flag = await _first_flag(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
            json={"ask_kind": "INFORMATION", "question": "What explains the July gap?"},
        )
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        asked = next(row for row in flags if row["flag_id"] == flag["flag_id"])
        assert asked["status"] == "EVIDENCE_REQUIRED"

    async def test_two_asks_accumulate_on_one_request(self, client, investigated):
        """The whole point of holding them. Two letters for one review is the
        thing the consolidation pass exists to prevent."""
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        assert len(flags) >= 2, "this case needs two issues to say anything"
        numbers = set()
        for index, flag in enumerate(flags[:2]):
            response = await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/ask",
                json={"ask_kind": "INFORMATION", "question": f"Question {index}?"},
            )
            assert response.status_code == 201, response.text
            numbers.add(response.json()["request_number"])
        assert len(numbers) == 1, "both asks belong to one request"
        assert response.json()["pending_items"] == 2


class TestFinishingTheReview:
    async def test_it_refuses_while_anything_is_undecided_and_names_what(self, client, investigated):
        await _decide_all(client, investigated, skip=1)
        response = await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "no decision" in detail
        assert "finished review" in detail

    async def test_the_auditor_can_overrule_the_refusal_having_seen_the_list(self, client, investigated):
        """The refusal is a first answer, not the only one.

        Refusing outright, from a button that was disabled until it would pass,
        is the worst of both: an auditor mid-review saw a greyed-out control and
        no statement of what was holding it. The names go in front of them and
        the judgement is theirs - they are the one who has read the file.
        """
        await _decide_all(client, investigated, skip=1)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/review-complete",
            json={"even_though_undecided": True},
        )

        assert response.status_code == 200, response.text

    async def test_what_was_undecided_is_recorded_rather_than_erased(self, client, investigated):
        """Overruling the refusal must not lose what it was refusing about.

        A letter drafted over four open issues has to be distinguishable
        afterwards from one drafted over none, which is the whole of what the
        refusal was protecting. The choice is the auditor's; the record of it
        is not optional.
        """
        await _decide_all(client, investigated, skip=1)
        await client.post(
            f"/api/cases/{investigated}/investigation/review-complete",
            json={"even_though_undecided": True},
        )

        timeline = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()
        completions = [entry for entry in timeline["entries"] if "review completed" in entry["title"].lower()]
        assert completions, "finishing the review recorded nothing"
        assert completions[0]["detail"]["undecided"] == "1"

    async def test_the_status_names_the_undecided_rather_than_counting_them(self, client, investigated):
        """Four are undecided sends an auditor back through twenty-one cards."""
        await _decide_all(client, investigated, skip=2)
        status = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        assert len(status["undecided"]) == 2
        assert all(item["flag_code"] for item in status["undecided"])
        assert status["can_complete"] is False

    async def test_a_review_that_asked_for_nothing_completes_and_drafts_no_letter(self, client, investigated):
        """Not a failure. There is no letter because there is nothing to ask,
        which is the best outcome a round can have."""
        await _decide_all(client, investigated)
        response = await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["correspondence_id"] is None
        assert body["items_drafted"] == 0
        assert body["status"]["can_complete"] is True

    async def test_the_asks_leave_as_one_letter_with_two_sections(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flags[0]['flag_id']}/ask",
            json={
                "ask_kind": "DOCUMENT",
                "question": "The statements for July to September 2025.",
                "document_kind": "BANK_STATEMENT",
            },
        )
        await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flags[1]['flag_id']}/ask",
            json={"ask_kind": "INFORMATION", "question": "What were the March credit notes for?"},
        )
        await _decide_all(client, investigated, skip=2)

        response = await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["items_drafted"] == 2
        assert body["correspondence_id"]
        assert body["status"]["awaiting_taxpayer"] == 2

        letters = (await client.get(f"/api/cases/{investigated}/investigation/correspondence")).json()
        drafted = next(letter for letter in letters["items"] if letter["id"] == body["correspondence_id"])
        assert "Documents requested" in drafted["body"]
        assert "Information requested" in drafted["body"]
        assert "What were the March credit notes for?" in drafted["body"], (
            "the question reaches the taxpayer in the auditor's own words"
        )

    async def test_a_second_review_does_not_add_to_a_batch_already_sent(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        first = (
            await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flags[0]['flag_id']}/ask",
                json={"ask_kind": "INFORMATION", "question": "First question?"},
            )
        ).json()
        await _decide_all(client, investigated, skip=1)
        await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})

        second = (
            await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flags[1]['flag_id']}/ask",
                json={"ask_kind": "INFORMATION", "question": "Second question?"},
            )
        ).json()
        assert second["request_number"] != first["request_number"]
        assert second["pending_items"] == 1, "a fresh batch, not an addition to the sent one"


class TestTheRecommendationReachesTheScreen:
    async def test_every_issue_arrives_with_an_action_and_a_reason(self, client, investigated):
        response = await client.get(f"/api/cases/{investigated}/investigation/flags")
        assert response.status_code == 200
        reassessments = response.json()["reassessments"]
        assert reassessments, "a round should reassess the issues it raised"
        for item in reassessments:
            assert item["recommended_action"], item["flag_code"]
            assert item["recommended_because"].strip(), item["flag_code"]

    async def test_a_document_is_named_only_where_one_is_recommended(self, client, investigated):
        reassessments = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()[
            "reassessments"
        ]
        for item in reassessments:
            if item["recommended_document_kind"]:
                assert item["recommended_action"] == "ASK_FOR_DOCUMENT", item["flag_code"]


class TestAnAskThatBelongsToNoIssue:
    """What the checks and the reading between them did not cover.

    Before this, an auditor who noticed something outside every rule had two
    options: attach the ask to the nearest issue that half fits, which leaves an
    evidence request filed against a rule that was never the point, or write the
    taxpayer their own email, which the case never sees.
    """

    async def test_it_joins_the_same_request_as_every_other_ask(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        from_issue = (
            await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flags[0]['flag_id']}/ask",
                json={"ask_kind": "INFORMATION", "question": "About this issue?"},
            )
        ).json()
        on_the_case = (
            await client.post(
                f"/api/cases/{investigated}/investigation/ask",
                json={"ask_kind": "INFORMATION", "question": "About nothing any check raised?"},
            )
        ).json()
        assert on_the_case["request_number"] == from_issue["request_number"]
        assert on_the_case["pending_items"] == 2

    async def test_it_settles_no_issue_because_it_is_about_none(self, client, investigated):
        """Nothing is decided by it. An ask that quietly marked an unrelated
        issue as answered would be worse than no ask at all."""
        before = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        await client.post(
            f"/api/cases/{investigated}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "Something nobody checked."},
        )
        after = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        assert after["decided"] == before["decided"]
        assert after["pending_questions"] == before["pending_questions"] + 1

    async def test_the_same_two_shapes_are_refused_the_same_way(self, client, investigated):
        missing_kind = await client.post(
            f"/api/cases/{investigated}/investigation/ask",
            json={"ask_kind": "DOCUMENT", "question": "The statements."},
        )
        assert missing_kind.status_code == 422

        both = await client.post(
            f"/api/cases/{investigated}/investigation/ask",
            json={
                "ask_kind": "INFORMATION",
                "question": "Why?",
                "document_kind": "BANK_STATEMENT",
            },
        )
        assert both.status_code == 422

    async def test_it_reaches_the_letter_the_review_drafts(self, client, investigated):
        await client.post(
            f"/api/cases/{investigated}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "Who are the three largest suppliers?"},
        )
        await _decide_all(client, investigated)
        body = (await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})).json()
        assert body["items_drafted"] == 1
        letters = (await client.get(f"/api/cases/{investigated}/investigation/correspondence")).json()
        drafted = next(letter for letter in letters["items"] if letter["id"] == body["correspondence_id"])
        assert "Who are the three largest suppliers?" in drafted["body"]


class TestACaseWhoseOnlyWorkWasAsking:
    """An auditor whose asks all came off the reading cards.

    The ask control is on every surface: a validation issue, a reconciliation
    that would not close, a reading awaiting agreement. On a case where the
    round raised nothing - or where the auditor worked the Readings tab and
    nothing else - every one of those asks is held against the case's pending
    request, and the screen that recorded them says nothing is sent until the
    review is finished.

    Finishing it has to be possible. The route never needed a flag: it drafts
    from the pending request, which is where every ask on every surface goes.
    What did need one was the bar carrying the button, which rendered only where
    the round had raised something to decide - so on such a case the asks were
    recorded, the auditor was told to finish a review, and there was no control
    anywhere that would finish it.
    """

    async def test_the_review_is_finishable_with_no_issues_to_decide(self, client, case_id):
        asked = await client.post(
            f"/api/cases/{case_id}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "What does account 1900 hold?"},
        )
        assert asked.status_code in (200, 201), asked.text

        status = (await client.get(f"/api/cases/{case_id}/investigation/review-status")).json()
        assert status["total"] == 0
        assert status["pending_questions"] == 1

        done = await client.post(f"/api/cases/{case_id}/investigation/review-complete", json={})

        assert done.status_code == 200, done.text
        assert done.json()["items_drafted"] == 1

    async def test_and_the_ask_is_in_the_letter_it_drafted(self, client, case_id):
        await client.post(
            f"/api/cases/{case_id}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "What does account 1900 hold?"},
        )
        body = (await client.post(f"/api/cases/{case_id}/investigation/review-complete", json={})).json()

        letters = (await client.get(f"/api/cases/{case_id}/investigation/correspondence")).json()
        drafted = next(item for item in letters["items"] if item["id"] == body["correspondence_id"])
        assert "What does account 1900 hold?" in drafted["body"]

    async def test_the_screen_shows_the_control_wherever_an_ask_is_waiting(self):
        """The bar renders on `total > 0` or on asks held, not on flags alone.

        Read from the source for the reason every frontend rule here is: there
        is no frontend test runner, and the property is one line of a condition
        that was wrong in a way nothing could see.
        """
        import pathlib
        import re

        src = (
            pathlib.Path(__file__).resolve().parents[2]
            / "frontend/src/components/investigation/InvestigationSection.tsx"
        )
        guard = re.search(r"if \(!status \|\|(.*?)\) return null", src.read_text(encoding="utf-8"))
        assert guard is not None, "the bar's render guard has moved"
        assert "pending === 0" in guard.group(1), (
            "the bar renders on the round's flags alone, so a case whose asks all came off the "
            "reading cards has nowhere to finish the review and no way to send them"
        )


class TestWhatElseIsWaiting:
    """The bar stands on four screens now, and warns about the case.

    The asking is on every surface - a reading awaiting agreement, the
    completeness check, a validation result - so the control that turns the
    asks into the letter is on them too. What it warns about cannot then be
    what is on the screen the auditor happens to be standing on: finishing from
    Readings with four comparisons undecided, or from Validation with sixty
    accounts unclassified, is a decision they are entitled to make and should
    not make without being told what it costs.

    It never blocks. These are queues an auditor settles rather than things
    they owe, and a letter that waited for every one of them would never be
    sent on a case with a long chart. The refusal that does exist is about
    undecided issues, and it is unchanged.
    """

    async def test_the_review_reports_the_queues_waiting_on_other_screens(self, client, investigated):
        status = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()

        assert status["outstanding"], "the review says nothing about what is waiting elsewhere"
        first = status["outstanding"][0]
        assert first["waiting"] > 0
        # Each one carries where it is settled, so the dialog can offer the way
        # there rather than naming a screen the auditor has to go and find.
        assert first["settle_at"] in {"RECEIVED_DOCUMENTS", "READINGS"}
        assert first["settled_on"]

    async def test_it_is_counted_the_same_way_the_round_s_pre_flight_counts_it(self, client, investigated):
        """One function behind both. Two ways of counting one queue is how two
        screens come to disagree about how much work is left - which is the
        thing pending.py was written to stop."""
        status = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        preflight = (await client.get(f"/api/cases/{investigated}/investigation/pending")).json()

        assert [(item["label"], item["waiting"]) for item in status["outstanding"]] == [
            (item["label"], item["waiting"]) for item in preflight["items"]
        ]

    async def test_but_none_of_it_stops_the_letter(self, client, investigated):
        """A warning, not a gate. The auditor decides."""
        await client.post(
            f"/api/cases/{investigated}/investigation/ask",
            json={"ask_kind": "INFORMATION", "question": "What does account 1900 hold?"},
        )
        await _decide_all(client, investigated)

        status = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        assert status["outstanding"], "nothing outstanding, so this proves nothing"
        assert status["can_complete"]

        done = await client.post(f"/api/cases/{investigated}/investigation/review-complete", json={})
        assert done.status_code == 200, done.text
        assert done.json()["items_drafted"] == 1

    def test_the_control_stands_on_every_screen_the_asking_happens_on(self):
        """Four placements, from one set of props.

        Read from the source because there is no frontend test runner, and
        because the property worth holding is not that a component exists - it
        is that the auditor can finish from where they are working. The asking
        is on validation results, readings, the completeness check and the
        issues; the letter was only on the last.
        """
        import pathlib

        src = pathlib.Path(__file__).resolve().parents[2] / "frontend/src/components/investigation"
        workspace = (src / "InvestigationWorkspace.tsx").read_text(encoding="utf-8")
        analysis = (src / "AnalysisTab.tsx").read_text(encoding="utf-8")

        # Readings and Completeness, placed in the workspace beside their tabs.
        assert workspace.count("<ReviewProgress {...finishing} />") == 2
        # Validation, which lives a level down and is handed the same props.
        assert "finishing={finishing}" in workspace
        assert "<ReviewProgress {...finishing} />" in analysis
        # And the issues, which had it all along, through the section itself.
        assert "<ReviewProgress" in (src / "InvestigationSection.tsx").read_text(encoding="utf-8")

    def test_and_it_is_one_control_rather_than_four(self):
        """Props, not a component built per screen. ReviewProgress holds the
        review's state, so one declared inside a render would be a new
        component every time - remounting it and closing the dialog the auditor
        was reading."""
        import pathlib

        src = (
            pathlib.Path(__file__).resolve().parents[2]
            / "frontend/src/components/investigation/InvestigationWorkspace.tsx"
        )
        body = src.read_text(encoding="utf-8")
        assert "const finishing = useMemo(" in body
        assert "const FinishTheReview = useCallback" not in body


class TestTheDecisionTravelsWithTheIssue:
    """The inbox counts what is left the way the review counts it.

    The Investigation inbox lists the issues as to decide, asked, and decided,
    and the bar above it counts the same issues from the decision recorded on
    each. Two decisions leave an issue's outcome where the engine put it - an
    ask, and keeping it under review - and the review counts the first as
    decided and the second as not. Read off the outcome and who decided, the two
    looked the same, and the list said three were left while the bar named five.
    So the reassessment carries the decision itself.
    """

    async def test_each_reassessment_carries_the_decision_recorded_on_it(self, client, investigated):
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        kept, confirmed = flags[0], flags[1]
        for flag, decision in ((kept, "KEEP_UNDER_REVIEW"), (confirmed, "CONFIRM_FINDING")):
            response = await client.post(
                f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/decision",
                json={"decision": decision, "rationale": "Read and recorded."},
            )
            assert response.status_code == 201, response.text

        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        decisions = {item["flag_id"]: item["decision"] for item in view["reassessments"]}

        assert decisions[kept["flag_id"]] == "KEEP_UNDER_REVIEW"
        assert decisions[confirmed["flag_id"]] == "CONFIRM_FINDING"
        # Nothing recorded is said as nothing, not as a decision nobody made.
        assert all(
            value is None
            for flag_id, value in decisions.items()
            if flag_id not in {kept["flag_id"], confirmed["flag_id"]}
        )

    async def test_an_issue_kept_under_review_is_still_one_the_review_waits_on(self, client, investigated):
        """The property the screen relies on: the decision it reads is the one
        the review counts from, and keeping an issue under review leaves it
        undecided there."""
        flag = await _first_flag(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/flags/{flag['flag_id']}/decision",
            json={"decision": "KEEP_UNDER_REVIEW", "rationale": "Not yet."},
        )
        assert response.status_code == 201, response.text

        status = (await client.get(f"/api/cases/{investigated}/investigation/review-status")).json()
        view = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()
        reassessment = next(item for item in view["reassessments"] if item["flag_id"] == flag["flag_id"])

        assert reassessment["decision"] == "KEEP_UNDER_REVIEW"
        assert reassessment["decided_by"], "the decision is recorded against a person"
        assert flag["flag_id"] in {item["flag_id"] for item in status["undecided"]}
