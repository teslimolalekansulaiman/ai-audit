"""The findings letter that asked the taxpayer for a document.

An audit outcome letter went out reading:

    Finding 1 - Sampled sales invoices establish the tax treatment of
    zero-VAT sales

    Observation:
    Requires Sales Invoice, which has not been provided.

Every word of that is the platform talking about itself. EV-INV-001 needs the
sales invoices to do its job; none were attached; the registry recorded the
rule as NOT_RUN and wrote that sentence as the reason. The validation screen
then offered "Confirm as a finding" on it like any other check, copied the
reason into the finding's statement, and the findings letter - which has said
in its own docstring since it was written that it carries confirmed findings
only - put it to the taxpayer as an observation about them.

Three separate things had to be true for that letter to exist, and each is
closed here rather than only the one nearest the screen:

- A check that examined nothing can be confirmed as a finding.
- A finding can reach the taxpayer without being CONFIRMED.
- The report drafter treats every field the case could not fill as prose to
  generate, including "Place of audit" and "Tax identification number".

The last is in this file because it is the same mistake in a different place:
the platform filling a gap in its own knowledge with words, and presenting the
result as something the audit established.
"""

import pytest

from app.investigation.report import NARRATIVE_SOURCES

pytestmark = pytest.mark.usefixtures("clean_tables")


async def _results(client, case_id) -> list[dict]:
    response = await client.get(f"/api/cases/{case_id}/investigation/validation")
    assert response.status_code == 200, response.text
    return [r for section in response.json()["sections"] for r in section["results"]]


async def _a_check_that_did_not_run(client, case_id) -> dict:
    results = await _results(client, case_id)
    blocked = [r for r in results if r["status"] == "NOT_RUN"]
    assert blocked, "the pack carries no sales invoices, so evidence checks cannot run"
    return blocked[0]


async def _a_check_that_ran(client, case_id) -> dict:
    results = await _results(client, case_id)
    ran = [r for r in results if r["status"] not in ("NOT_RUN",)]
    assert ran, "the pack raises exceptions, so something ran"
    return ran[0]


class TestAConfirmedFindingRestsOnACheckThatLooked:
    async def test_a_check_that_did_not_run_cannot_be_confirmed(self, client, investigated):
        """The whole chain, at its first link.

        The screen no longer offers the button, but a screen is not a
        guarantee: the rule is that a check which examined nothing has found
        nothing, and it holds wherever the request comes from.
        """
        check = await _a_check_that_did_not_run(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={
                "title": check["rule_name"],
                "statement": check["summary"] or check["skipped_reason"],
                "status": "CONFIRMED",
                "related_reference": check["rule_code"],
            },
        )
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert check["rule_code"] in detail
        assert "found nothing to confirm" in detail

    async def test_the_refusal_says_what_the_check_was_waiting_for(self, client, investigated):
        """A refusal an auditor cannot act on is an obstacle, not a guarantee.

        It names the document, because asking for it is the thing to do next
        and the ask control is on the same panel.
        """
        check = await _a_check_that_did_not_run(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={
                "title": check["rule_name"],
                "statement": "anything",
                "related_reference": check["rule_code"],
            },
        )
        assert response.status_code == 422
        assert check["skipped_reason"][:40] in response.json()["detail"]

    async def test_a_check_that_ran_is_still_confirmable(self, client, investigated):
        """The gate closes on one case and must not close on the other."""
        check = await _a_check_that_ran(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={
                "title": check["rule_name"],
                "statement": check["summary"] or "What the check found.",
                "status": "CONFIRMED",
                "related_reference": check["rule_code"],
            },
        )
        assert response.status_code == 201, response.text

    async def test_the_auditor_may_still_write_it_themselves(self, client, investigated):
        """Records never provided is a real matter, and an auditor is entitled
        to raise it. What they may not do is attribute it to a check that
        examined nothing, because the report presents a finding as measured.
        So the refusal is on the attribution, never on the observation."""
        check = await _a_check_that_did_not_run(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={
                "title": "Sales invoices were not provided",
                "statement": (
                    "The sales invoices requested on 3 March were not supplied, so the treatment "
                    "of the zero-rated lines could not be established."
                ),
                "status": "CONFIRMED",
            },
        )
        assert response.status_code == 201, response.text
        assert response.json()["origin"] == "AUDITOR_ADDED"
        assert check["rule_code"] not in response.json()["statement"]


class TestOnlyAConfirmedFindingReachesTheTaxpayer:
    async def test_an_unconfirmed_finding_is_not_written_into_the_letter(self, client, investigated):
        """`findings_for` returns every finding on the case, and the letter
        took the lot. A lead the auditor was still thinking about went out as
        a settled allegation."""
        await _confirm_a_finding(client, investigated)
        lead = await client.post(
            f"/api/cases/{investigated}/investigation/findings",
            json={
                "title": "Possible unbilled intercompany recharge",
                "statement": "Worth a look before this is put to anyone.",
                "status": "POTENTIAL_ISSUE",
            },
        )
        assert lead.status_code == 201, lead.text
        await _finalize(client, investigated)

        letter = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/findings", json={}
        )
        assert letter.status_code == 201, letter.text
        body = letter.json()["body"]
        assert "Possible unbilled intercompany recharge" not in body
        assert "Worth a look before this is put to anyone." not in body

    async def test_a_selection_of_nothing_confirmed_is_refused_with_a_reason(self, client, investigated):
        """Silently drafting a clean-bill letter would be the worse failure:
        the auditor picked findings and got a letter saying there were none."""
        await _confirm_a_finding(client, investigated)
        lead = (
            await client.post(
                f"/api/cases/{investigated}/investigation/findings",
                json={
                    "title": "Still deciding",
                    "statement": "Not put to anyone yet.",
                    "status": "REQUIRES_FURTHER_INVESTIGATION",
                },
            )
        ).json()
        await _finalize(client, investigated)

        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/findings",
            json={"finding_ids": [lead["id"]]},
        )
        assert response.status_code == 422, response.text
        assert "confirmed" in response.json()["detail"]


class TestTheReportDraftsProseAndNothingElse:
    def test_a_fact_is_never_a_field_a_model_fills(self):
        """The drafter asked a model to write every field the case record
        could not supply, from a list of findings. Most of them are facts - a
        tax identification number, a place of audit, a report date - and a
        model given findings and asked for a place of audit will produce one.
        Rule 3 forbids that, and no guard downstream catches it, because an
        invented place of audit reads exactly like a real one."""
        for fact in (
            "case.tin",
            "case.vat_number",
            "case.place_of_audit",
            "case.period",
            "case.case_number",
            "case.creation_reason",
            "report.date",
            "case.team",
            "outcome.confirmed_vat_impact",
        ):
            assert fact not in NARRATIVE_SOURCES, fact

    def test_the_sections_an_auditor_would_write_are_drafted(self):
        """Narrowing it must not empty it: the point of the drafter is the
        prose an auditor would otherwise face blank."""
        for prose in (
            "outcome.procedures",
            "outcome.basis_for_proceeding",
            "outcome.evidence_reviewed",
            "outcome.treatment_adopted",
        ):
            assert prose in NARRATIVE_SOURCES, prose

    def test_everything_the_template_leaves_to_the_auditor_stays_theirs(self):
        """The supplied template binds "Audit objectives" and "Meeting date" to
        the same `auditor` source, so the platform cannot tell which of them is
        prose. Reading the label to decide would be tuning to the .docx in
        front of us, and that file is the client's to replace - so none of them
        is drafted, which is also what the template says they are."""
        assert "auditor" not in NARRATIVE_SOURCES

    async def test_only_the_outcome_sections_are_put_to_a_model(self, client, investigated, monkeypatch):
        """Every field the case record could not fill used to get its own call,
        one after another. On the supplied template that is over twenty, for
        work with no order to it - and most of them are facts."""
        from app.ai import drafting

        asked: list[str] = []
        original = drafting.draft_narrative

        async def record(**kwargs):
            asked.append(kwargs["section_label"])
            return await original(**kwargs)

        monkeypatch.setattr(drafting, "draft_narrative", record)

        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 201, response.text

        assert len(asked) <= len(NARRATIVE_SOURCES), asked
        for fact in ("Taxpayer TIN", "Audit Case ID", "Place of conduct of Audit", "Meeting date"):
            assert fact not in asked


async def _confirm_a_finding(client, case_id) -> dict:
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    target = next(f for f in flags if f["vat_impact"] is not None)
    await client.post(
        f"/api/cases/{case_id}/investigation/flags/{target['flag_id']}/decision",
        json={"decision": "CONFIRM_FINDING", "rationale": "Unexplained after review."},
    )
    outcome = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
    return next(f for f in outcome["findings"] if f["flag_id"] == target["flag_id"])


async def _finalize(client, case_id) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/outcome/finalize",
        json={"acknowledge_warnings": True, "finalized_by": "Sara Al-Juhani"},
    )
    assert response.status_code == 201, response.text
    return response.json()
