"""The investigation, through the API an auditor's screen actually calls.

What these check is the boundary rather than the reasoning: that a question can
be opened, that the states a person alone may set are refused to everything
else, and that confirming one produces a finding which says on its face what
kind of evidence stands behind it.
"""

import pytest

BASE = "/api/cases/{case_id}/investigation"


async def _raise(client, case_id: str, statement: str, **kw) -> dict:
    response = await client.post(
        f"{BASE.format(case_id=case_id)}/hypotheses",
        json={"statement": statement, **kw},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _decide(client, case_id: str, hypothesis_id: str, state: str, reason: str):
    return await client.post(
        f"{BASE.format(case_id=case_id)}/hypotheses/{hypothesis_id}/decision",
        json={"state": state, "reason": reason},
    )


@pytest.mark.asyncio
class TestRaisingAQuestion:
    async def test_an_auditor_can_open_one_against_no_rule(self, client, case_id):
        """An audit reaches things the rulebook does not look for."""
        body = await _raise(client, case_id, "The Riyadh branch stopped invoicing in March.")

        assert body["origin"] == "AUDITOR_RAISED"
        assert body["state"] == "PROPOSED"
        assert body["measured"] is False
        # The authenticated identity, not whatever the body claimed: the router
        # overwrites the caller's actor, because a caller's claim is not evidence.
        assert body["created_by"] and body["created_by"] != "Auditor"

    async def test_it_can_name_what_would_settle_it(self, client, case_id):
        """Which is what turns a note into an ask that can actually be sent."""
        body = await _raise(
            client,
            case_id,
            "Branch invoicing stopped.",
            would_settle_it=["SALES_INVOICE"],
        )
        assert "SALES_INVOICE" in body["would_settle_it"]

    async def test_an_empty_statement_is_refused(self, client, case_id):
        response = await client.post(f"{BASE.format(case_id=case_id)}/hypotheses", json={"statement": "   "})
        assert response.status_code == 422

    async def test_it_appears_on_the_panel(self, client, case_id):
        await _raise(client, case_id, "Something worth checking.")
        response = await client.get(f"{BASE.format(case_id=case_id)}/hypotheses")

        assert response.status_code == 200
        body = response.json()
        assert len(body["hypotheses"]) == 1
        assert body["counts"]["PROPOSED"] == 1


@pytest.mark.asyncio
class TestSettlingAQuestion:
    async def test_an_auditor_may_confirm_one_nothing_tested(self, client, case_id):
        """They often know what the file does not.

        A gate that demanded a passing probe before a person could record what
        they had established elsewhere would push them to fabricate one.
        """
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        response = await _decide(
            client, case_id, opened["id"], "CONFIRMED", "Confirmed against the contract file."
        )

        assert response.status_code == 200, response.text
        assert response.json()["state"] == "CONFIRMED"

    async def test_confirming_writes_a_finding_that_says_where_it_came_from(self, client, case_id):
        """A tested explanation and a rule firing on a population are different
        claims, and the report is entitled to say which it is looking at."""
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        await _decide(client, case_id, opened["id"], "CONFIRMED", "Confirmed on the contracts.")

        findings = await client.get(f"{BASE.format(case_id=case_id)}/findings")
        assert findings.status_code == 200
        body = findings.json()
        assert len(body) == 1
        assert body[0]["origin"] == "INVESTIGATION_CONFIRMED"

    async def test_confirming_twice_does_not_write_two_findings(self, client, case_id):
        """The same conclusion counted twice would inflate the assessment."""
        opened = await _raise(client, case_id, "Unbilled intercompany recharges.")
        await _decide(client, case_id, opened["id"], "CONFIRMED", "Confirmed.")
        await _decide(client, case_id, opened["id"], "DISMISSED", "On reflection, no.")
        await _decide(client, case_id, opened["id"], "CONFIRMED", "Reinstated.")

        findings = await client.get(f"{BASE.format(case_id=case_id)}/findings")
        assert len(findings.json()) == 1

    async def test_a_decision_with_no_reason_is_refused_whoever_makes_it(self, client, case_id):
        """A decision nobody can account for six months later is not defensible."""
        opened = await _raise(client, case_id, "Something.")
        response = await _decide(client, case_id, opened["id"], "CONFIRMED", "   ")

        assert response.status_code == 409
        assert "No reason was given" in response.json()["detail"]

    async def test_a_refused_move_says_which_rule_stopped_it(self, client, case_id):
        """Rather than the screen simply not changing."""
        opened = await _raise(client, case_id, "Something.")
        response = await _decide(client, case_id, opened["id"], "SUPPORTED", "the numbers look right")

        assert response.status_code == 409
        assert "cannot become" in response.json()["detail"]

    async def test_a_refusal_is_still_written_to_the_history(self, client, case_id):
        """A blocked overreach that left no trace is indistinguishable from
        restraint, whether it came from a model or from a mis-click."""
        opened = await _raise(client, case_id, "Something.")
        await _decide(client, case_id, opened["id"], "SUPPORTED", "the numbers look right")

        panel = await client.get(f"{BASE.format(case_id=case_id)}/hypotheses")
        (record,) = panel.json()["hypotheses"]
        history = record["history"]
        assert len(history) == 1
        assert history[0]["applied"] is False
        assert history[0]["to_state"] == "SUPPORTED"

    async def test_deciding_on_a_question_that_is_not_there_is_a_404(self, client, case_id):
        import uuid

        response = await _decide(client, case_id, str(uuid.uuid4()), "CONFIRMED", "yes")
        assert response.status_code == 404


@pytest.mark.asyncio
class TestThePanelBeforeAnythingHasRun:
    async def test_it_says_why_there_is_nothing_to_investigate(self, client, case_id):
        response = await client.get(f"{BASE.format(case_id=case_id)}/hypotheses")

        assert response.status_code == 200
        body = response.json()
        assert body["hypotheses"] == []
        assert "Run an investigation round first" in (body["unavailable_reason"] or "")

    async def test_a_pass_cannot_run_without_a_round(self, client, case_id):
        response = await client.post(f"{BASE.format(case_id=case_id)}/hypotheses/run", json={})
        assert response.status_code == 409
        assert "no completed round" in response.json()["detail"]


@pytest.mark.asyncio
class TestTheRoundDoesTheReadingItself:
    """It used to sit behind a second button, and an auditor had to know.

    A round ran the rules, the reconciliations and the per-issue narrative, and
    stopped. Everything that reads rather than measures - the regulations
    against this file, the register descriptions, the bank wordings, the
    questions the totals raise - waited behind "Run a pass" on a screen two
    clicks away. So the auditor who ran the analysis and read the result had
    been shown one half of it and had no way of knowing there was another.
    """

    async def test_a_round_opens_the_questions_without_being_asked_twice(self, client, investigated):
        panel = await client.get(f"{BASE.format(case_id=investigated)}/hypotheses")

        assert panel.status_code == 200
        body = panel.json()
        assert body["hypotheses"], "the round should have opened these itself"

    async def test_the_panel_says_the_reading_has_happened(self, client, investigated):
        """As a fact, not as an inference from a list that happens to be full.

        An empty panel means one of two opposite things - nothing has read the
        file yet, or it read the file and raised nothing - and only this tells
        the two apart.
        """
        after = await client.get(f"{BASE.format(case_id=investigated)}/hypotheses")
        assert after.json()["read_beyond_the_checks"] is True

    async def test_before_a_round_it_says_the_reading_has_not(self, client, case_id):
        before = await client.get(f"{BASE.format(case_id=case_id)}/hypotheses")
        assert before.json()["read_beyond_the_checks"] is False


@pytest.mark.asyncio
class TestAgainstARealRound:
    async def test_the_arithmetic_raises_questions_with_no_model_configured(self, client, investigated):
        """The property the whole arrangement exists to preserve.

        No model answers in the test environment. Every question the
        deterministic layer can raise is still opened, recorded with its
        evidence, and shown as untouched - which is the honest state.
        """
        response = await client.post(f"{BASE.format(case_id=investigated)}/hypotheses/run", json={})
        assert response.status_code == 201, response.text
        body = response.json()

        assert body["hypotheses"], "the arithmetic should have raised something"
        assert all(item["state"] == "PROPOSED" for item in body["hypotheses"])
        assert all(item["measured"] for item in body["hypotheses"])

    async def test_it_says_plainly_that_nothing_explained_them(self, client, investigated):
        response = await client.post(f"{BASE.format(case_id=investigated)}/hypotheses/run", json={})
        body = response.json()
        assert "no model" in body["note"].lower() or "stand-in" in body["note"].lower()

    async def test_the_questions_carry_the_evidence_they_were_raised_from(self, client, investigated):
        """References rather than figures, so a later round showing a different
        number does not silently rewrite what was investigated."""
        await client.post(f"{BASE.format(case_id=investigated)}/hypotheses/run", json={})
        panel = await client.get(f"{BASE.format(case_id=investigated)}/hypotheses")

        records = panel.json()["hypotheses"]
        assert any(record["signal_refs"] for record in records)
        assert all(record["signal_statement"] for record in records)

    async def test_running_twice_does_not_double_the_questions(self, client, investigated):
        """A rule that fires again is the same question."""
        first = await client.post(f"{BASE.format(case_id=investigated)}/hypotheses/run", json={})
        second = await client.post(f"{BASE.format(case_id=investigated)}/hypotheses/run", json={})
        assert len(first.json()["hypotheses"]) == len(second.json()["hypotheses"])
