"""Taxpayer correspondence, the finalize gate, and the audit report.

The properties these lock in are the ones the audit depends on: a letter never
carries internal analysis, a report is never built before the auditor finalizes,
a resolved flag never becomes a finding, and a finalized outcome is never edited
in place.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.investigation.correspondence import (
    CaseHeader,
    FindingLine,
    RequestLine,
    compose_findings_communication,
    compose_information_request,
    internal_leaks,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

HEADER = CaseHeader(
    case_number="VAT-2026-00006",
    taxpayer_name="Al Faisaliah Retail Group",
    tax_period_from=date(2025, 1, 1),
    tax_period_to=date(2025, 3, 31),
    manager="Abdulrahman Al-Otaibi",
    officer="Jawaher Al-Amri",
)


def _files(name, data):
    return [("files", (name, data, XLSX))]


async def _upload(client, case_id, kind, name, data):
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=_files(name, data),
    )
    assert response.status_code == 201, response.text
    assert not response.json()["rejected"]


async def _clear_blocking_exceptions(client, case_id) -> int:
    """Deals with every Critical exception, the way an auditor would.

    A Critical refuses sign-off while the investigation has concluded nothing,
    so any test about what happens *after* sign-off has to get past that first.
    Accepting each with a reason is the auditor's own route through, it is
    recorded against them, and it leaves nothing carried open - which keeps
    these tests about the report rather than about the gate.
    """
    log = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
    for found in log["blocking"]:
        response = await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{found['id']}",
            json={
                "status": "ACCEPTED",
                "owner": "Sara Al-Juhani",
                "note": "Reviewed with the taxpayer and accepted for this period.",
            },
        )
        assert response.status_code == 200, response.text
    return len(log["blocking"])


@pytest.fixture
async def investigated(client, case_id, pack) -> str:
    """A case with the pack loaded, one round run, and sign-off unblocked.

    The pack is built with faults in it, so the rulebook raises Critical
    exceptions against it and the sign-off gate refuses. Every test below is
    about what the outcome and the report do once finalizing is possible, so
    the gate is cleared here rather than in each of them.
    """
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    response = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})
    assert response.status_code == 201, response.text
    await _clear_blocking_exceptions(client, case_id)
    return case_id


@pytest.fixture
async def investigated_with_open_criticals(client, case_id, pack) -> str:
    """Like `investigated`, but the Criticals are left standing.

    `investigated` clears them so the rest of the suite tests the report
    rather than the gate. This is the one fixture that deliberately does not,
    because what it tests is what the report does with what was left open.
    """
    await _upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
    await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
    await _upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
    response = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})
    assert response.status_code == 201, response.text
    return case_id


class TestComposedCorrespondence:
    """The composer is pure, so what it will and will not say is testable."""

    def test_a_request_lists_only_what_was_approved(self):
        draft = compose_information_request(
            HEADER,
            [
                RequestLine(
                    document_kind=None,
                    kind_label="Sales invoices",
                    description="Evidence of the export condition",
                    transaction_refs=["SI-0001", "SI-0002"],
                )
            ],
            due_at=date(2026, 9, 30),
        )
        assert "Al Faisaliah Retail Group" in draft.body
        assert "Sales invoices" in draft.body
        assert "SI-0001, SI-0002" in draft.body
        assert "2026-09-30" in draft.body
        assert "2025-01-01 to 2025-03-31" in draft.subject

    def test_a_long_sample_is_summarised_rather_than_listed_in_full(self):
        draft = compose_information_request(
            HEADER,
            [RequestLine(None, "Sales invoices", "", transaction_refs=[f"SI-{n:04d}" for n in range(30)])],
        )
        assert "and 20 further reference(s)" in draft.body

    def test_no_composed_request_carries_internal_vocabulary(self):
        draft = compose_information_request(
            HEADER,
            [RequestLine(None, "Sales invoices", "Evidence of the treatment claimed")],
        )
        assert internal_leaks(draft.body) == []

    def test_a_findings_letter_reports_only_the_findings_given(self):
        draft = compose_findings_communication(
            HEADER,
            [
                FindingLine(
                    title="Output VAT understated",
                    statement="Declared output VAT does not follow from the amounts declared.",
                    amount=Decimal("1128268.43"),
                    vat_impact=Decimal("74515.67"),
                    regulatory_reference="Output tax on taxable supplies",
                )
            ],
        )
        assert "Finding 1 - Output VAT understated" in draft.body
        assert "SAR 74,515.67" in draft.body
        assert "Output tax on taxable supplies" in draft.body
        assert internal_leaks(draft.body) == []

    def test_a_findings_letter_with_nothing_confirmed_says_so(self):
        draft = compose_findings_communication(HEADER, [])
        assert "did not identify any matters requiring adjustment" in draft.body
        assert draft.provenance["finding_count"] == 0

    def test_no_total_is_stated_when_nothing_could_be_quantified(self):
        """A total implies every finding was priced; some cannot be."""
        draft = compose_findings_communication(
            HEADER, [FindingLine(title="Zero-rating", statement="Treatment unevidenced.")]
        )
        assert draft.provenance["total_vat_impact"] is None

    def test_the_guard_catches_internal_vocabulary(self):
        assert internal_leaks("The audit flag was raised at CRITICAL severity")
        assert internal_leaks("Please provide the sales invoices listed below") == []


class TestRequestCorrespondence:
    async def test_a_letter_needs_a_request_behind_it(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": "00000000-0000-0000-0000-000000000000"},
        )
        assert response.status_code == 422

    async def test_drafting_from_an_approved_request(self, client, investigated):
        request_id = await _make_request(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": request_id, "due_at": "2026-09-30"},
        )
        assert response.status_code == 201, response.text
        letter = response.json()
        assert letter["kind"] == "INFORMATION_REQUEST"
        assert letter["status"] == "DRAFT"
        assert letter["request_number"] == "REQ-001"
        assert "Dear" in letter["body"]
        assert letter["provenance"]["internal_terms_check"] == "clean"

    async def test_a_second_request_asks_for_something_new_rather_than_chasing(self, client, investigated):
        """The opening request says what the audit needs to begin. A later one
        asks for what the analysis turned out to need, which is a different
        letter - and not a chase, because nothing in it was asked for before."""
        first = await _make_request(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": first},
        )
        second = await _make_request(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": second},
        )
        assert response.json()["kind"] == "ADDITIONAL_REQUEST"
        assert response.json()["kind_label"] == "Additional documents requested"

    async def test_redrafting_the_same_request_does_not_make_it_a_later_one(self, client, investigated):
        """A second version of one letter is the same ask, worded again. The
        rule counts the requests behind the letters rather than the letters, so
        redrafting the opening request cannot promote it."""
        request_id = await _make_request(client, investigated)
        base = f"/api/cases/{investigated}/investigation/correspondence"
        first = (await client.post(f"{base}/request", json={"request_id": request_id})).json()
        second = (await client.post(f"{base}/request", json={"request_id": request_id})).json()
        assert first["kind"] == "INFORMATION_REQUEST"
        assert second["kind"] == "INFORMATION_REQUEST"

    async def test_a_chase_does_not_make_the_first_real_request_a_follow_up(self, client, investigated):
        """The bug the old rule had. It counted every request-family letter, so
        a completeness chase drafted first made the opening ask of the whole
        audit arrive under the heading of a follow-up."""
        from app.db import SessionLocal
        from app.investigation.enums import CorrespondenceStatus, CorrespondenceType
        from app.investigation.models import Correspondence

        async with SessionLocal() as session:
            session.add(
                Correspondence(
                    case_id=uuid.UUID(investigated),
                    kind=CorrespondenceType.FOLLOW_UP_REQUEST,
                    status=CorrespondenceStatus.DRAFT,
                    subject="Outstanding information",
                    body="Please provide the outstanding items.",
                    generated_body="Please provide the outstanding items.",
                )
            )
            await session.commit()

        request_id = await _make_request(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": request_id},
        )
        assert response.json()["kind"] == "INFORMATION_REQUEST"

    async def test_a_later_request_letter_acknowledges_what_already_arrived(self, client, investigated):
        """The wording follows the kind. An additional request that opened
        "please provide the following" would read, to a taxpayer who has already
        sent three registers, as though none of them had been received."""
        first = await _make_request(client, investigated)
        base = f"/api/cases/{investigated}/investigation/correspondence"
        await client.post(f"{base}/request", json={"request_id": first})
        second = await _make_request(client, investigated)
        letter = (await client.post(f"{base}/request", json={"request_id": second})).json()
        assert "Further to the information already provided" in letter["generated_body"]

    async def test_edits_are_kept_apart_from_the_generated_draft(self, client, investigated):
        request_id = await _make_request(client, investigated)
        created = (
            await client.post(
                f"/api/cases/{investigated}/investigation/correspondence/request",
                json={"request_id": request_id},
            )
        ).json()

        response = await client.patch(
            f"/api/cases/{investigated}/investigation/correspondence/{created['id']}",
            json={"body": created["body"] + "\n\nPS: use the portal."},
        )
        assert response.status_code == 200
        edited = response.json()
        assert edited["auditor_edited"] is True
        assert edited["generated_body"] == created["body"]
        assert edited["body"] != edited["generated_body"]

    async def test_approving_records_who_and_when_but_sends_nothing(self, client, investigated):
        request_id = await _make_request(client, investigated)
        created = (
            await client.post(
                f"/api/cases/{investigated}/investigation/correspondence/request",
                json={"request_id": request_id},
            )
        ).json()
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/correspondence/{created['id']}",
            json={"status": "APPROVED", "approved_by": "Sara Al-Juhani"},
            headers={"x-goog-authenticated-user-email": "s.aljuhani@zatca.test"},
        )
        approved = response.json()
        assert approved["status"] == "APPROVED"
        assert approved["approved_by"] == "s.aljuhani@zatca.test"
        assert approved["approved_at"] is not None

    async def test_redrafting_supersedes_rather_than_overwrites(self, client, investigated):
        request_id = await _make_request(client, investigated)
        base = f"/api/cases/{investigated}/investigation/correspondence"
        first = (await client.post(f"{base}/request", json={"request_id": request_id})).json()
        second = (await client.post(f"{base}/request", json={"request_id": request_id})).json()
        assert second["version"] == first["version"] + 1

        history = (await client.get(base)).json()["items"]
        statuses = {item["id"]: item["status"] for item in history}
        assert statuses[first["id"]] == "SUPERSEDED"
        assert statuses[second["id"]] == "DRAFT"

    async def test_history_holds_every_letter(self, client, investigated):
        request_id = await _make_request(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": request_id},
        )
        view = (await client.get(f"/api/cases/{investigated}/investigation/correspondence")).json()
        assert view["items"]
        entry = view["items"][0]
        assert entry["kind_label"]
        assert entry["round_number"] == 1
        assert entry["request_number"] == "REQ-001"


class TestRecommendationEditing:
    async def test_the_auditor_may_rewrite_what_is_asked_for(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        target = view["recommendations"][0]
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{target['id']}",
            json={"proves": "Contracts for the affected supplies", "scope_note": "Q1 only"},
        )
        assert response.status_code == 200
        edited = response.json()
        assert edited["proves"] == "Contracts for the affected supplies"
        # An altered item reads as EDITED, so an untouched one stays visible.
        assert edited["status"] == "EDITED"

    async def test_the_auditor_may_choose_the_sample(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        target = view["recommendations"][0]
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/recommendations/{target['id']}",
            json={"sample_references": ["SI-0001", "SI-0002", "SI-0003"]},
        )
        edited = response.json()
        assert edited["sample_count"] == 3
        assert [s["reference"] for s in edited["samples"]] == ["SI-0001", "SI-0002", "SI-0003"]
        assert edited["sampling_method"] == "Auditor-selected transactions"

    async def test_the_auditor_may_add_an_item_the_system_did_not_propose(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/recommendations",
            json={
                "document_kind": "CONTRACT",
                "proves": "The commercial terms of the disputed supplies",
                "scope_note": "Top five customers",
            },
        )
        assert response.status_code == 201, response.text
        added = response.json()
        assert added["origin"] == "AUDITOR"
        assert added["status"] == "APPROVED"

    async def test_a_system_recommendation_is_rejected_not_deleted(self, client, investigated):
        """The round keeps the record of what was proposed."""
        view = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        target = view["recommendations"][0]
        response = await client.delete(
            f"/api/cases/{investigated}/investigation/recommendations/{target['id']}"
        )
        assert response.status_code == 204

        after = (await client.get(f"/api/cases/{investigated}/investigation/evidence")).json()
        still_there = next(r for r in after["recommendations"] if r["id"] == target["id"])
        assert still_there["status"] == "REJECTED"


class TestOutcome:
    async def test_the_outcome_consolidates_the_investigation(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert view["status"] in ("IN_PROGRESS", "READY_FOR_FINALIZATION")
        assert view["counters"]["investigation_rounds"] == 1
        assert view["investigation_performed"]
        assert view["evidence_reviewed"]

    async def test_the_outcome_carries_every_bridge_the_round_built(self, client, investigated):
        """Stated as which bridges, not how many.

        This asserted a count of four, which broke the moment a fifth bridge
        was added and would not have noticed the four becoming four different
        ones. What matters is that the outcome carries the net position - the
        figure an assessment is actually about - alongside the two sides it is
        made of, rather than summarising a subset.
        """
        recon = (await client.get(f"/api/cases/{investigated}/investigation/reconciliation")).json()
        outcome = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()

        built = {entry["kind"] for entry in recon["reconciliations"]}
        assert {row["kind"] for row in outcome["reconciliation_summary"]} == built
        assert "NET_VAT" in built, "the outcome must carry the figure the assessment is about"

    async def test_warnings_name_what_is_outstanding(self, client, investigated):
        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        codes = {w["code"] for w in view["warnings"]}
        assert "MATERIAL_ISSUES_UNDECIDED" in codes
        assert all(w["message"] for w in view["warnings"])

    async def test_finalizing_asks_before_it_acts(self, client, investigated):
        response = await client.post(f"/api/cases/{investigated}/investigation/outcome/finalize", json={})
        assert response.status_code == 201
        body = response.json()
        assert body["finalized"] is False
        assert body["requires_confirmation"] is True
        assert body["warnings"]

    async def test_warnings_never_block_a_professional_judgement(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/outcome/finalize",
            json={"acknowledge_warnings": True, "finalized_by": "Sara Al-Juhani"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["finalized"] is True
        # What was outstanding is recorded against the version, not discarded.
        assert body["unresolved"]

    async def test_a_critical_exception_blocks_where_a_warning_only_asks(self, client, case_id, pack):
        """The two look alike on screen and behave completely differently.

        A warning is the auditor's judgement to make and acknowledging it
        proceeds. A Critical refuses while nothing has been concluded, and no
        acknowledgement gets past it - what is being signed off at that point
        is a screen nobody has read, so the way through is to deal with the
        exception or to confirm what the investigation found, never to tick a
        box here. (That the auditor's own conclusion opens the gate is
        tests/test_exception_log.py's TestSignOff.)
        """
        await _upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

        blocked = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert blocked["blockers"], "the demo register carries Critical exceptions"
        assert blocked["can_finalize"] is False
        assert blocked["blockers"][0]["rule_ids"], "the gate names what to open"

        refused = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"acknowledge_warnings": True, "finalized_by": "Sara Al-Juhani"},
        )
        assert refused.status_code != 201, refused.text

        cleared = await _clear_blocking_exceptions(client, case_id)
        assert cleared > 0
        after = (await client.get(f"/api/cases/{case_id}/investigation/outcome")).json()
        assert after["blockers"] == []
        assert after["can_finalize"] is True

    async def test_finalizing_moves_the_case_to_its_reporting_stage(self, client, investigated):
        await _finalize(client, investigated)
        cases = (await client.get("/api/cases")).json()
        case = next(c for c in cases if c["id"] == investigated)
        assert case["status"] == "AUDIT_REPORT_CREATION"

    async def test_a_second_finalization_is_refused(self, client, investigated):
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/outcome/finalize",
            json={"acknowledge_warnings": True},
        )
        assert response.status_code == 409

    async def test_reopening_keeps_the_finalized_version(self, client, investigated):
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/outcome/reopen",
            json={"reason": "Further customs documentation supplied."},
        )
        assert response.status_code == 201

        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert view["status"] != "FINALIZED"
        assert view["history"][0]["status"] == "SUPERSEDED"
        assert view["history"][0]["reopened_reason"].startswith("Further customs")

    async def test_finalizing_again_creates_the_next_version(self, client, investigated):
        await _finalize(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/outcome/reopen", json={"reason": "More work."}
        )
        second = await _finalize(client, investigated)
        assert second["version"] == 2

        view = (await client.get(f"/api/cases/{investigated}/investigation/outcome")).json()
        assert [entry["version"] for entry in view["history"]] == [2, 1]


class TestFindings:
    async def test_a_confirmed_finding_is_seeded_from_its_flag(self, client, investigated):
        finding = await _confirm_a_finding(client, investigated)
        assert finding["title"]
        assert finding["statement"]
        assert finding["auditor_edited"] is False

    async def test_every_reportable_field_is_the_auditors(self, client, investigated):
        finding = await _confirm_a_finding(client, investigated)
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
            json={
                "title": "Output VAT understated",
                "statement": "Restated in the auditor's words.",
                "amount": "1000.00",
                "vat_impact": "150.00",
                "regulatory_reference": "Article 20",
                "supporting_evidence": ["invoice-sample.xlsx"],
                "auditor_comment": "Agreed with the supervisor.",
            },
        )
        assert response.status_code == 200
        edited = response.json()
        assert edited["title"] == "Output VAT understated"
        assert edited["vat_impact"] == "150.00"
        assert edited["supporting_evidence"] == ["invoice-sample.xlsx"]
        assert edited["auditor_edited"] is True

    async def test_clearing_a_figure_is_explicit(self, client, investigated):
        """An omitted field means leave it, never erase it."""
        finding = await _confirm_a_finding(client, investigated)
        untouched = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"title": "Renamed"},
            )
        ).json()
        assert untouched["vat_impact"] == finding["vat_impact"]

        cleared = (
            await client.patch(
                f"/api/cases/{investigated}/investigation/findings/{finding['id']}",
                json={"clear_vat_impact": True},
            )
        ).json()
        assert cleared["vat_impact"] is None


class TestAuditReport:
    async def test_no_report_before_the_auditor_finalizes(self, client, investigated):
        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 409
        assert "Finalize" in response.json()["detail"]

    async def test_the_report_populates_from_the_finalized_outcome(self, client, investigated):
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        assert response.status_code == 201, response.text
        report = response.json()

        assert report["outcome_version"] == 1
        # The sections are the supplied template's, not one of our devising.
        keys = [s["key"] for s in report["sections"]]
        assert keys[0] == "taxpayer_information"
        assert "audit_outcome" in keys and "risk_feedback" in keys
        by_key = {b["key"]: b for b in report["sections"][0]["blocks"]}
        assert by_key["taxpayer_name"]["value"]
        assert by_key["taxpayer_name"]["source"] == "POPULATED"

    async def test_nothing_is_invented_for_a_field_the_case_cannot_supply(self, client, investigated):
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json={})).json()
        # The case records no priority rating, so the template's row stays empty.
        section = next(s for s in report["sections"] if s["key"] == "audit_case_information")
        block = next(b for b in section["blocks"] if b["key"] == "priority")
        assert block["value"] == ""
        assert block["source"] == "NEEDS_AUDITOR_INPUT"
        # The template's own hint is carried through rather than discarded.
        assert "1,2 or 3" in block["guidance"]
        assert report["fields_needing_input"] >= 1

    async def test_a_resolved_flag_is_not_reported_as_a_finding(self, client, investigated):
        """A flag raised and then settled must not appear because it once existed."""
        flags = (await client.get(f"/api/cases/{investigated}/investigation/flags")).json()["flags"]
        settled = flags[0]
        await client.post(
            f"/api/cases/{investigated}/investigation/flags/{settled['flag_id']}/decision",
            json={"decision": "RESOLVE", "rationale": "Answered by the register itself."},
        )
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json={})).json()
        section = next(s for s in report["sections"] if s["key"] == "audit_outcome")
        block = next(b for b in section["blocks"] if b["key"] == "audit_findings")
        assert settled["title"] not in block["value"]

    async def test_the_report_is_editable_and_the_edit_is_attributed(self, client, investigated):
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        response = await client.patch(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "section_key": "audit_outcome",
                "block_key": "audit_recommendations",
                "value": "Issue an assessment for the period and re-review next quarter.",
            },
        )
        assert response.status_code == 200
        edited = response.json()
        block = next(
            b
            for s in edited["sections"]
            if s["key"] == "audit_outcome"
            for b in s["blocks"]
            if b["key"] == "audit_recommendations"
        )
        assert block["value"].startswith("Issue an assessment")
        assert block["source"] == "AUDITOR_EDITED"

    async def test_an_edit_survives_a_reload(self, client, investigated):
        """A JSON column edited in place looks unchanged to SQLAlchemy."""
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        await client.patch(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "section_key": "audit_outcome",
                "block_key": "audit_recommendations",
                "value": "Re-review the following quarter.",
            },
        )
        reloaded = (await client.get(f"/api/cases/{investigated}/investigation/report")).json()
        block = next(
            b
            for s in reloaded["sections"]
            if s["key"] == "audit_outcome"
            for b in s["blocks"]
            if b["key"] == "audit_recommendations"
        )
        assert block["value"] == "Re-review the following quarter."
        assert block["source"] == "AUDITOR_EDITED"

    async def test_a_supplied_template_is_used_as_given(self, client, investigated):
        """The report capability takes a template; it does not invent a format."""
        from app.investigation import report as report_service

        await _finalize(client, investigated)
        templates = (await client.get(f"/api/cases/{investigated}/investigation/report/templates")).json()
        assert any(t["is_default"] for t in templates)
        assert all(t["section_count"] > 0 for t in templates)
        # The structure is read from the supplied .docx, not written in code.
        default = next(t for t in templates if t["is_default"])
        assert default["source_filename"].endswith(".docx")
        title, sections, filename = report_service.load_supplied_template()
        assert filename.endswith(".docx")
        assert [s["key"] for s in sections][0] == "taxpayer_information"

    async def test_traceability_links_a_finding_to_its_investigation(self, client, investigated):
        finding = await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json={})).json()
        chain = report["traceability"][finding["id"]]
        assert chain["flag_code"]
        assert chain["round_number"] == 1


class TestCarriedOpenCriticalsInTheReport:
    """A sign-off carrying an undecided Critical must say so on the page.

    Confirming a finding opens the gate past an open Critical; it does not make
    the Critical go away. The version records it as carried open, and a report
    that never printed that would let the one thing that made this sign-off
    different from a clean one disappear between the outcome screen and the
    document a reader actually sees.
    """

    async def _sign_off_with_a_critical_left_open(self, client, case_id) -> dict:
        finding = await _confirm_a_finding(client, case_id)
        blocking = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()["blocking"]
        assert blocking, "the demo register should still carry an open Critical to test against"
        await _finalize(client, case_id)
        return finding

    async def test_it_appears_under_future_audits(self, client, investigated_with_open_criticals):
        await self._sign_off_with_a_critical_left_open(client, investigated_with_open_criticals)
        report = (
            await client.post(f"/api/cases/{investigated_with_open_criticals}/investigation/report", json={})
        ).json()
        section = next(s for s in report["sections"] if s["key"] == "audit_outcome")
        block = next(b for b in section["blocks"] if b["key"] == "future_audits")
        assert "Critical exception" in block["value"]
        assert "open and undecided at sign-off" in block["value"]
        assert block["source"] == "POPULATED"

    async def test_an_accepted_exception_is_not_repeated_as_open(
        self, client, investigated_with_open_criticals
    ):
        """Accepting one is a decision, recorded with a reason where the
        exception lives. Printing it here too would say a settled matter is
        still open, which is the wrong direction to be wrong."""
        case_id = investigated_with_open_criticals
        await _confirm_a_finding(client, case_id)
        log = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
        first = log["blocking"][0]
        await client.patch(
            f"/api/cases/{case_id}/investigation/exceptions/{first['id']}",
            json={"status": "ACCEPTED", "owner": "Sara Al-Juhani", "note": "Reviewed and accepted."},
        )
        await _finalize(client, case_id)
        report = (await client.post(f"/api/cases/{case_id}/investigation/report", json={})).json()
        section = next(s for s in report["sections"] if s["key"] == "audit_outcome")
        block = next(b for b in section["blocks"] if b["key"] == "future_audits")
        # Other exceptions may share this rule_id with a different evidence_ref
        # and still be open, so what must not appear is this one row - the
        # exact reference the auditor accepted.
        assert first["evidence_ref"] not in block["value"]

    async def test_a_clean_sign_off_carries_nothing_extra(self, client, investigated):
        """`investigated` clears every Critical before finalizing, so nothing
        here should read as carried open."""
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        report = (await client.post(f"/api/cases/{investigated}/investigation/report", json={})).json()
        section = next(s for s in report["sections"] if s["key"] == "audit_outcome")
        block = next(b for b in section["blocks"] if b["key"] == "future_audits")
        assert "Critical exception" not in block["value"]


class TestFindingsCommunication:
    async def test_refused_before_finalization(self, client, investigated):
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/findings", json={}
        )
        assert response.status_code == 409

    async def test_drafted_from_confirmed_findings_only(self, client, investigated):
        finding = await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/findings",
            json={"due_at": "2026-10-15"},
        )
        assert response.status_code == 201, response.text
        letter = response.json()
        assert letter["kind"] == "FINDINGS_COMMUNICATION"
        assert finding["title"] in letter["body"]
        assert "2026-10-15" in letter["body"]
        assert internal_leaks(letter["body"]) == []

    async def test_the_auditor_chooses_which_findings_to_communicate(self, client, investigated):
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        response = await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/findings",
            json={"finding_ids": []},
        )
        assert response.status_code == 201
        assert response.json()["provenance"]["finding_count"] >= 1

    async def test_it_is_a_separate_output_from_the_report(self, client, investigated):
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        await client.post(f"/api/cases/{investigated}/investigation/correspondence/findings", json={})
        report = (await client.get(f"/api/cases/{investigated}/investigation/report")).json()
        letter = (await client.get(f"/api/cases/{investigated}/investigation/correspondence")).json()[
            "items"
        ][0]
        # The internal report carries the traceability chain; the letter does not.
        assert report["traceability"]
        assert "traceability" not in letter


class TestTimeline:
    async def test_the_new_activity_is_recorded(self, client, investigated):
        request_id = await _make_request(client, investigated)
        await client.post(
            f"/api/cases/{investigated}/investigation/correspondence/request",
            json={"request_id": request_id},
        )
        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})

        entries = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()["entries"]
        types = {e["event_type"] for e in entries}
        assert {"CORRESPONDENCE_DRAFTED", "OUTCOME_FINALIZED", "REPORT_DRAFTED"} <= types


# ---------------------------------------------------------------- helpers
async def _make_request(client, case_id) -> str:
    """Approves one recommendation and raises a taxpayer request from it."""
    view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
    pending = [r for r in view["recommendations"] if r["status"] in ("PROPOSED", "EDITED")]
    target = pending[0]
    await client.patch(
        f"/api/cases/{case_id}/investigation/recommendations/{target['id']}",
        json={"status": "APPROVED"},
    )
    response = await client.post(
        f"/api/cases/{case_id}/investigation/requests",
        json={"recommendation_ids": [target["id"]], "notes": ""},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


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


class TestSuppliedTemplate:
    """The report format comes from the client's Word document, not from code."""

    def test_the_supplied_docx_parses_into_sections_and_fields(self):
        from app.investigation import report as report_service

        title, sections, filename = report_service.load_supplied_template()
        assert title == "Audit report"
        assert filename == "audit_report_template.docx"
        assert [s["title"] for s in sections] == [
            "Taxpayer information",
            "Audit Case information",
            "Assigned Audit Team information",
            "Taxpayer documentation",
            "Audit Outcome",
            "Risk feedback",
        ]
        assert sum(len(s["fields"]) for s in sections) == 35

    def test_the_templates_own_guidance_is_carried_through(self):
        from app.investigation import report as report_service

        _, sections, _ = report_service.load_supplied_template()
        outcome = next(s for s in sections if s["key"] == "audit_outcome")
        activities = next(f for f in outcome["fields"] if f["key"] == "description_of_audit_activities")
        assert "records examined" in activities["guidance"]

    def test_an_unrecognised_label_is_left_for_the_auditor(self):
        """An unfamiliar template is safe to accept: nothing is guessed at."""
        from app.investigation import report as report_service

        _, sections, _ = report_service.load_supplied_template()
        case_info = next(s for s in sections if s["key"] == "audit_case_information")
        priority = next(f for f in case_info["fields"] if f["key"] == "priority")
        assert priority["source"] == "auditor"

    def test_a_file_that_is_not_a_template_is_refused(self):
        from app.investigation import docx_template

        with pytest.raises(docx_template.TemplateError):
            docx_template.parse(b"not a word document")

    def test_labels_normalise_to_stable_keys(self):
        from app.investigation.docx_template import normalise, slug

        assert normalise("Taxpayer TIN:") == "taxpayer tin"
        assert normalise("Documents required/obtained") == "documents required obtained"
        assert slug("Description of Audit activities") == "description_of_audit_activities"


class TestWordExport:
    """The draft written back into the supplied template as a Word document."""

    async def test_export_needs_a_drafted_report(self, client, investigated):
        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")
        assert response.status_code == 404
        assert "Draft the audit report" in response.json()["detail"]

    async def test_the_export_is_a_word_document_named_for_the_case(self, client, investigated):
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert ".docx" in response.headers["content-disposition"]
        assert response.content[:2] == b"PK"

    async def test_the_export_is_the_template_with_its_values_filled(self, client, investigated):
        """The label cells are the template's; only the value cells are written."""
        import zipfile
        from io import BytesIO

        from app.investigation import report as report_service

        await _confirm_a_finding(client, investigated)
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")

        original = _rows(report_service.TEMPLATE_FILE.read_bytes())
        filled = _rows(response.content)
        assert len(filled) == len(original)
        for before, after in zip(original, filled, strict=True):
            assert before[0] == after[0], "a label cell was overwritten"

        text = "\n".join(" ".join(cell) for row in filled for cell in row)
        assert "Al Faisaliah" not in text  # the fixture case, not the demo one
        assert "Qassim Dairy Products Co." in text
        assert "VAT-2026-" in text

        # The document survives a round trip through the parser Word would use.
        with zipfile.ZipFile(BytesIO(response.content)) as archive:
            assert "word/document.xml" in archive.namelist()
            # A leftover deleted item in the source would make Word call it corrupt.
            assert not any(n.startswith("[trash]/") for n in archive.namelist())

    async def test_auditor_edits_reach_the_exported_document(self, client, investigated):
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        await client.patch(
            f"/api/cases/{investigated}/investigation/report",
            json={
                "section_key": "audit_outcome",
                "block_key": "audit_recommendations",
                "value": "Issue an assessment and re-review next quarter.",
            },
        )
        response = await client.get(f"/api/cases/{investigated}/investigation/report/export")
        text = "\n".join(" ".join(cell) for row in _rows(response.content) for cell in row)
        assert "Issue an assessment and re-review next quarter." in text

    async def test_exporting_is_recorded_on_the_timeline(self, client, investigated):
        await _finalize(client, investigated)
        await client.post(f"/api/cases/{investigated}/investigation/report", json={})
        await client.get(f"/api/cases/{investigated}/investigation/report/export")

        entries = (await client.get(f"/api/cases/{investigated}/investigation/timeline")).json()["entries"]
        assert any("exported to Word" in e["title"] for e in entries)

    def test_a_value_with_several_lines_becomes_several_paragraphs(self):
        from app.investigation import report as report_service
        from app.investigation.docx_template import fill

        out = fill(
            report_service.TEMPLATE_FILE.read_bytes(),
            {"taxpayer_contact_details": "Telephone: 1\nAddress: 2\nE-mail: 3"},
        )
        row = next(row for row in _rows(out) if row[0] and row[0][0].startswith("Taxpayer contact"))
        assert row[1] == ["Telephone: 1", "Address: 2", "E-mail: 3"]

    def test_a_field_with_no_value_keeps_what_the_template_had(self):
        """An unfilled row still reads as the template intended."""
        from app.investigation import report as report_service
        from app.investigation.docx_template import fill

        source = report_service.TEMPLATE_FILE.read_bytes()
        untouched = _rows(fill(source, {}))
        assert untouched == _rows(source)


def _rows(data: bytes) -> list[list[list[str]]]:
    """The template's table as plain text, the way Word would read it."""
    import xml.etree.ElementTree as ET
    import zipfile
    from io import BytesIO

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns = {"w": w}
    with zipfile.ZipFile(BytesIO(data)) as archive:
        xml = archive.read("word/document.xml")
    table = ET.fromstring(xml).find("w:body", ns).find("w:tbl", ns)
    out = []
    for row in table.findall("w:tr", ns):
        cells = []
        for cell in row.findall("w:tc", ns):
            lines = [
                "".join(node.text or "" for node in paragraph.iter(f"{{{w}}}t")).strip()
                for paragraph in cell.findall("w:p", ns)
            ]
            cells.append([line for line in lines if line])
        out.append(cells)
    return out
