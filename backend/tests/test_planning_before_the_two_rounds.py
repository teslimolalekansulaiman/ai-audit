"""Planning, then two rounds.

A case's first run used to be Round 1 whatever it held. With only the return on
the case, that round tested almost nothing and its real output was a request
for the registers - so the documents the taxpayer then sent got one round of
testing and no re-test. A run made before the case holds anything a check can
test line by line is now planning: round 0, not one of the two. It runs every
check the documents support, proposes the evidence the return calls for, and
replaces itself when run again. The first run once the registers are on the
case is Round 1.

And the investigator weighs what planning proposed: a document it judges not
required stays on the plan, set aside with its reason; a priority moves only
with a reason; evidence it adds is the investigation's, and joins nothing the
auditor has already decided.
"""

from __future__ import annotations

import json

import app.llm.service as llm_service
from app.ai import case_investigator as ci
from app.llm.types import CompletionResult
from tests.conftest import attach
from tests.return_fixtures import CONSISTENT, workbook


async def _run(client, case_id, trigger: str = "INITIAL"):
    return await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": trigger})


async def _get(client, case_id, path: str) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/{path}")
    assert response.status_code == 200, response.text
    return response.json()


async def _return_on_the_case(client, case_id) -> None:
    """The return attached and named, as the auditor names a sheet the reader could not place.

    Named rather than detected: a form with plain column headings reads as a
    register as readily as a return, and which it is was never this test's
    question.
    """
    await attach(client, case_id, "VAT_RETURN", "return.xlsx", workbook(CONSISTENT))
    for sheet in (await _get(client, case_id, "summary"))["unassigned"]:
        named = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{sheet['id']}",
            json={"document_kind": "VAT_RETURN", "override_reason": "The return as filed for the period."},
        )
        assert named.status_code == 200, named.text


async def _planned(client, case_id) -> dict:
    await _return_on_the_case(client, case_id)
    response = await _run(client, case_id)
    assert response.status_code == 201, response.text
    return response.json()


def _proposed(evidence: dict, kind: str) -> dict:
    return next(entry for entry in evidence["recommendations"] if entry["document_kind"] == kind)


class TestAReturnAloneIsPlanned:
    async def test_the_run_button_says_planning_before_it_is_pressed(self, client, case_id):
        await _return_on_the_case(client, case_id)
        next_run = (await _get(client, case_id, "summary"))["next_run"]

        assert (next_run["planning"], next_run["label"], next_run["rounds_left"]) == (True, "Planning", 2)
        assert "not one of the two rounds" in next_run["reason"]

    async def test_the_first_run_on_a_return_alone_is_planning(self, client, case_id):
        ran = await _planned(client, case_id)

        assert (ran["round_number"], ran["trigger"], ran["label"], ran["planning"]) == (
            0,
            "PLANNING",
            "Planning",
            True,
        )

    async def test_planning_proposes_what_each_line_of_the_return_calls_for(self, client, case_id):
        await _planned(client, case_id)
        evidence = await _get(client, case_id, "evidence")

        assert (evidence["planning"], evidence["round_label"]) == (True, "Planning")
        kinds = {entry["document_kind"] for entry in evidence["recommendations"]}
        assert {"SALES_REGISTER", "PURCHASE_REGISTER", "CONTRACT", "CUSTOMS_IMPORT", "TRIAL_BALANCE"} <= kinds
        # Nil on this return, so asked for by nobody.
        assert not kinds & {"TAXPAYER_EXPORTS", "CUSTOMS_EXPORT", "REVERSE_CHARGE_PURCHASES"}

        sales = _proposed(evidence, "SALES_REGISTER")
        assert {line["key"] for line in sales["scope"]["populations"]} == {"1.1", "1.2", "1.3", "3", "5"}
        assert sales["origin"] == "SYSTEM" and sales["issues"] == []

    async def test_the_assessment_says_nothing_weighed_it_when_no_model_did(self, client, case_id):
        await _planned(client, case_id)
        assessment = (await _get(client, case_id, "evidence"))["assessment"]

        assert assessment["weighing"]["weighed"] is False
        assert "no model is configured" in assessment["weighing"]["note"]
        assert [entry["key"] for entry in assessment["populations"]][:3] == ["1.1", "1.2", "1.3"]

    async def test_the_return_alone_runs_the_checks_it_supports(self, client, case_id):
        await _planned(client, case_id)
        results = {
            result["rule_code"]: result
            for section in (await _get(client, case_id, "validation"))["sections"]
            for result in section["results"]
        }

        for code in ("VR-TOT-001", "VR-TOT-002", "VR-RAT-001", "VR-NIL-001", "VR-DUE-001"):
            assert results[code]["status"] == "PASSED", (code, results[code]["skipped_reason"])
        # And the rulebook's net check, which reads only the return.
        rulebook = await _get(client, case_id, "exceptions?phase=2")
        net = next(entry for entry in rulebook["outcomes"] if entry["rule_id"] == "VAT-MATH-022")
        assert net["status"] == "PASSED", net

    async def test_planning_again_replaces_planning_and_keeps_the_auditors_decisions(self, client, case_id):
        await _planned(client, case_id)
        contract = _proposed(await _get(client, case_id, "evidence"), "CONTRACT")
        decided = await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{contract['id']}",
            json={"status": "APPROVED", "scope_note": "The supply contracts only."},
        )
        assert decided.status_code == 200, decided.text

        again = await _run(client, case_id, "ENHANCED")
        assert again.status_code == 201, again.text
        assert again.json()["round_number"] == 0

        summary = await _get(client, case_id, "summary")
        assert [entry["round_number"] for entry in summary["rounds"]] == [0]
        carried = _proposed(await _get(client, case_id, "evidence"), "CONTRACT")
        assert (carried["status"], carried["scope_note"]) == ("APPROVED", "The supply contracts only.")

    async def test_an_ask_the_auditor_added_survives_planning_again(self, client, case_id):
        await _planned(client, case_id)
        added = await client.post(
            f"/api/cases/{case_id}/investigation/recommendations",
            json={
                "document_kind": "POS_REPORT",
                "proves": "Daily takings for the period.",
                "priority": "HIGH",
                "scope_note": "Every branch.",
            },
        )
        assert added.status_code == 201, added.text

        assert (await _run(client, case_id, "ENHANCED")).status_code == 201
        kept = _proposed(await _get(client, case_id, "evidence"), "POS_REPORT")
        assert (kept["origin"], kept["status"], kept["proves"], kept["scope_note"]) == (
            "AUDITOR",
            "APPROVED",
            "Daily takings for the period.",
            "Every branch.",
        )

    async def test_an_ask_already_sent_as_a_request_is_not_carried_twice(self, client, case_id):
        await _planned(client, case_id)
        added = await client.post(
            f"/api/cases/{case_id}/investigation/recommendations",
            json={"document_kind": "POS_REPORT", "proves": "Daily takings for the period."},
        )
        made = await client.post(
            f"/api/cases/{case_id}/investigation/requests", json={"recommendation_ids": [added.json()["id"]]}
        )
        assert made.status_code == 201, made.text

        assert (await _run(client, case_id, "ENHANCED")).status_code == 201
        evidence = await _get(client, case_id, "evidence")
        assert not [entry for entry in evidence["recommendations"] if entry["document_kind"] == "POS_REPORT"]

    async def test_the_investigation_says_it_is_planning(self, client, case_id):
        await _planned(client, case_id)
        timeline = await _get(client, case_id, "timeline")
        started = [entry for entry in timeline["entries"] if entry["event_type"] == "ROUND_STARTED"]

        assert [(entry["title"], entry["round_number"]) for entry in started] == [("Planning started", 0)]


class TestPlanningIsNotOneOfTheTwoRounds:
    async def test_the_registers_arriving_start_round_one(self, client, case_id, pack):
        await _planned(client, case_id)
        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)

        assert (await _get(client, case_id, "summary"))["next_run"]["label"] == "Round 1"
        first = await _run(client, case_id, "INITIAL")
        assert first.status_code == 201, first.text
        assert (first.json()["round_number"], first.json()["trigger"]) == (1, "INITIAL")

    async def test_two_rounds_after_planning_and_no_third(self, client, case_id, pack):
        await _planned(client, case_id)
        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)

        assert (await _run(client, case_id)).status_code == 201
        assert (await _run(client, case_id, "ENHANCED")).status_code == 201
        third = await _run(client, case_id, "ENHANCED")
        assert third.status_code == 409
        assert "further evidence" in third.text

        summary = await _get(client, case_id, "summary")
        assert [entry["label"] for entry in summary["rounds"]] == ["Planning", "Round 1", "Round 2"]
        assert summary["next_run"]["refused"]
        outcome = await _get(client, case_id, "outcome")
        assert outcome["counters"]["investigation_rounds"] == 2

    async def test_what_the_case_holds_is_not_asked_for_again_in_round_one(self, client, case_id, pack):
        await _planned(client, case_id)
        await attach(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        assert (await _run(client, case_id)).status_code == 201

        evidence = await _get(client, case_id, "evidence")
        standard = next(entry for entry in evidence["assessment"]["populations"] if entry["key"] == "1.1")
        assert standard["needs"][0]["state"] == "HELD"
        assert not [
            entry
            for entry in evidence["recommendations"]
            if entry["document_kind"] == "SALES_REGISTER" and entry["status"] == "PROPOSED"
        ]

    async def test_a_case_holding_its_registers_starts_at_round_one(self, client, investigated):
        summary = await _get(client, investigated, "summary")

        assert [entry["round_number"] for entry in summary["rounds"]] == [1]
        assert summary["rounds"][0]["planning"] is False

    async def test_a_relationship_is_still_promised_a_round_after_planning(self, client, case_id):
        await _planned(client, case_id)

        assert (await _get(client, case_id, "relationships"))["rounds_left"] is True

    async def test_finalising_on_planning_alone_says_nothing_was_tested(self, client, case_id):
        await _planned(client, case_id)
        warnings = {entry["code"] for entry in (await _get(client, case_id, "outcome"))["warnings"]}

        assert "PLANNING_ONLY" in warnings

    async def test_no_round_is_null_and_not_planning(self, client, case_id):
        assert (await _get(client, case_id, "validation"))["round_number"] is None
        assert (await _get(client, case_id, "evidence"))["round_label"] == ""


# ------------------------------------------------------ the weighing
def _scripted(monkeypatch, *reports: dict) -> list:
    """The investigator answers with these reports in turn; every other agent gets the stand-in."""
    queue = list(reports)
    briefs: list = []

    async def complete(self, *, role, messages, context=None, **kwargs):
        if context is not None and context.agent == ci.AGENT and queue:
            briefs.append(messages[-1].content)
            return CompletionResult(text=json.dumps(queue.pop(0)), model="scripted")
        return CompletionResult(text=json.dumps({"stand_in": True}), model="scripted")

    monkeypatch.setattr(llm_service.LLMService, "complete", complete)
    return briefs


def _report(**evidence) -> dict:
    return {"report": {"summary": "", "hypotheses": [], "requests": [], "evidence": evidence}}


SET_ASIDE_CONTRACTS = [
    {
        "candidate": f"{line}|CONTRACT",
        "required": False,
        "why": "The case already holds the terms these supplies were made under.",
    }
    for line in ("1.2", "1.3", "5")
]


class TestTheInvestigatorWeighsThePlan:
    async def test_the_brief_lists_each_candidate_by_line(self, client, case_id, monkeypatch):
        briefs = _scripted(monkeypatch, _report())
        await _planned(client, case_id)

        assert briefs, "the investigator was not asked"
        assert "candidate 1.3|CONTRACT" in briefs[0]
        assert "Case VAT-" in briefs[0] and "planning" in briefs[0]

    async def test_a_document_no_line_needs_is_set_aside_with_its_reason(self, client, case_id, monkeypatch):
        _scripted(monkeypatch, _report(decisions=SET_ASIDE_CONTRACTS))
        await _planned(client, case_id)
        evidence = await _get(client, case_id, "evidence")

        contract = _proposed(evidence, "CONTRACT")
        assert contract["status"] == "REJECTED"
        assert contract["scope"]["set_aside"]["by"] == "investigation"
        government = next(entry for entry in evidence["assessment"]["populations"] if entry["key"] == "1.3")
        assert {need["document"]: need["state"] for need in government["needs"]}["CONTRACT"] == "SET_ASIDE"
        assert evidence["assessment"]["weighing"]["weighed"] is True

    async def test_a_document_another_line_still_needs_stays_proposed(self, client, case_id, monkeypatch):
        _scripted(monkeypatch, _report(decisions=SET_ASIDE_CONTRACTS[:1]))
        await _planned(client, case_id)

        assert _proposed(await _get(client, case_id, "evidence"), "CONTRACT")["status"] == "PROPOSED"

    async def test_a_priority_moves_only_with_a_reason_and_says_from_what(self, client, case_id, monkeypatch):
        moved = {
            "candidate": "11|EXEMPT_PURCHASES",
            "required": True,
            "why": "The case was opened on how exempt purchases were treated.",
            "priority": "HIGH",
        }
        _scripted(monkeypatch, _report(decisions=[moved]))
        await _planned(client, case_id)

        exempt = _proposed(await _get(client, case_id, "evidence"), "EXEMPT_PURCHASES")
        assert exempt["priority"] == "HIGH"
        assert exempt["scope"]["priority_change"]["from"] == "MEDIUM"

    async def test_evidence_the_investigation_adds_is_proposed_as_its_own(self, client, case_id, monkeypatch):
        added = {
            "population": "1.1",
            "document": "POS_REPORT",
            "why": "The case was opened on a risk of sales that were never invoiced.",
            "priority": "HIGH",
        }
        _scripted(monkeypatch, _report(additional=[added]))
        await _planned(client, case_id)
        evidence = await _get(client, case_id, "evidence")

        pos = _proposed(evidence, "POS_REPORT")
        assert (pos["origin"], pos["status"], pos["priority"]) == ("INVESTIGATION", "PROPOSED", "HIGH")
        assert [line["key"] for line in pos["scope"]["populations"]] == ["1.1"]
        standard = next(entry for entry in evidence["assessment"]["populations"] if entry["key"] == "1.1")
        assert any(need.get("added") for need in standard["needs"])

    async def test_nothing_the_auditor_decided_is_overruled(self, client, case_id, monkeypatch):
        _scripted(monkeypatch, _report(), _report(decisions=SET_ASIDE_CONTRACTS))
        await _planned(client, case_id)
        contract = _proposed(await _get(client, case_id, "evidence"), "CONTRACT")
        await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{contract['id']}",
            json={"status": "APPROVED"},
        )

        assert (await _run(client, case_id, "ENHANCED")).status_code == 201
        assert _proposed(await _get(client, case_id, "evidence"), "CONTRACT")["status"] == "APPROVED"
