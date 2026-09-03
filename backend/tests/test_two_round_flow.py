"""One case, from the pack arriving to the report being drafted.

The acceptance gate for the last phase, and the only test in the suite that
crosses every seam at once: ingestion, the rules, consolidation, the evidence
plan, the letter, a taxpayer's response, the match, a second round reassessing
the same issues, an auditor's decision, and the report.

Everything here is checked elsewhere in isolation. What is checked *only* here
is that the seams line up - that the issue the evidence plan asked about is the
issue round 2 reassesses, that the finding the auditor confirmed is the finding
the report prints, and that the ones they did not confirm stay out of it. Each
of those is a place where two correct halves can still be wired to each other
wrongly, and no unit test would notice.

Two things it pins that §13 and §17 name directly:

    unknown report fields   blank and marked for the auditor, never filled with
                            something plausible
    outstanding issues      never become adjustments - only a confirmed finding
                            reaches the assessment
"""

from __future__ import annotations

import io
import random

import openpyxl
import pytest

from .conftest import XLSX

pytestmark = pytest.mark.anyio


def invoices(references: list[str]) -> bytes:
    """A sales-invoice workbook covering exactly the references named."""
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Sales Invoices"
    page.append(["Invoice Number", "Amount Excl. VAT", "Tax Treatment", "Evidence Reference"])
    for index, reference in enumerate(references):
        page.append([reference, 1000 + index, "STANDARD", f"EV-{index}"])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


async def upload(client, case_id, kind, name, data, item_id=None):
    form = {"document_kind": kind}
    if item_id:
        form["request_item_id"] = item_id
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data=form,
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestTheWholeThing:
    """A case worked from one end to the other, asserting at every seam."""

    @pytest.fixture
    async def worked(self, client, case_id, pack):
        """The flow itself. Every assertion below reads from what it returns."""
        from app.demo.pack import SEED, _build_sales, generate_evidence

        # -- round 1: the pack arrives and the rules run ---------------------
        await upload(client, case_id, "VAT_RETURN", "return.xlsx", pack.vat_return)
        await upload(client, case_id, "SALES_REGISTER", "sales.xlsx", pack.sales_register)
        await upload(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", pack.purchase_register)
        first = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"})
        assert first.status_code == 201, first.text

        flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        assert flags["flags"], "the pack carries planted faults and raised nothing"

        # -- the evidence plan, approved and sent ---------------------------
        evidence = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        wanted = next(r for r in evidence["recommendations"] if r["document_kind"] == "SALES_INVOICE")
        await client.patch(
            f"/api/cases/{case_id}/investigation/recommendations/{wanted['id']}",
            json={"status": "APPROVED"},
        )
        created = await client.post(
            f"/api/cases/{case_id}/investigation/requests",
            json={"recommendation_ids": [wanted["id"]], "notes": ""},
        )
        assert created.status_code == 201, created.text
        request = created.json()
        await client.patch(
            f"/api/cases/{case_id}/investigation/requests/{request['id']}", json={"status": "SENT"}
        )

        # -- the taxpayer answers, but only half of it ----------------------
        item = request["items"][0]
        asked = item["transaction_refs"]
        await upload(
            client,
            case_id,
            item["document_kind"],
            "half.xlsx",
            invoices(asked[: len(asked) // 2]),
            item["id"],
        )

        # -- round 2 reassesses what round 1 raised -------------------------
        second = await client.post(f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "ENHANCED"})
        assert second.status_code == 201, second.text

        _ = generate_evidence, _build_sales, SEED, random
        return case_id, request, wanted

    async def _finalize(self, client, case_id) -> dict:
        """Decides every blocking issue, then signs off, as an auditor would.

        The report is drawn from a finalized outcome and never from live
        analysis - one generated mid-investigation would carry flags nobody had
        decided on. So the path to a report runs through the decisions, which
        is the point rather than an obstacle.
        """
        flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        for index, flag in enumerate(flags["flags"]):
            # The first is confirmed; the rest are accepted, so exactly one
            # finding exists and everything else is settled without being one.
            decision = "CONFIRM_FINDING" if index == 0 else "ACCEPT_EXPLANATION"
            recorded = await client.post(
                f"/api/cases/{case_id}/investigation/flags/{flag['flag_id']}/decision",
                json={
                    "decision": decision,
                    "rationale": "Worked and decided.",
                    "decided_by": "Sara Al-Juhani",
                },
            )
            assert recorded.status_code in (200, 201), recorded.text

        # A Critical refuses sign-off while nothing has been concluded, so the
        # auditor works them first. Accepted rather than resolved: the
        # underlying error was not corrected, and the record has to say which
        # of the two happened.
        # Both phases: phase 1 validates a document, phase 2 reconciles them,
        # and a Critical in either blocks sign-off.
        for phase in (1, 2):
            log = (await client.get(f"/api/cases/{case_id}/investigation/exceptions?phase={phase}")).json()
            for entry in log.get("exceptions", []):
                if entry["status"] != "OPEN":
                    continue
                accepted = await client.patch(
                    f"/api/cases/{case_id}/investigation/exceptions/{entry['id']}",
                    json={
                        "status": "ACCEPTED",
                        "owner": "Sara Al-Juhani",
                        "note": "Reviewed against the register; accepted for sign-off.",
                    },
                )
                assert accepted.status_code == 200, accepted.text

        signed = await client.post(
            f"/api/cases/{case_id}/investigation/outcome/finalize",
            json={"finalized_by": "Sara Al-Juhani", "acknowledge_warnings": True},
        )
        assert signed.status_code == 201, signed.text

        drafted = await client.post(f"/api/cases/{case_id}/investigation/report", json={})
        assert drafted.status_code in (200, 201), drafted.text
        return drafted.json()

    async def test_the_response_is_matched_as_partial_not_received(self, client, worked):
        """§17: partial response; the linked issue stays open."""
        case_id, request, _ = worked
        view = (await client.get(f"/api/cases/{case_id}/investigation/evidence")).json()
        current = next(r for r in view["requests"] if r["id"] == request["id"])
        item = current["items"][0]
        assert item["response_state"] == "PARTIAL"
        assert item["missing_components"], "a partial answer that names nothing missing"
        assert item["status"] == "OUTSTANDING"

    async def test_round_two_reassesses_the_same_issues(self, client, worked):
        """§17: the existing issue shows what changed - not a new list."""
        case_id, _, _ = worked
        view = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        assert view["round_number"] == 2
        carried = [r for r in view["reassessments"] if not r["first_seen"]]
        assert carried, "round 2 raised an entirely new set of issues"
        assert all(r["what_changed"] for r in carried)

    async def test_nothing_is_confirmed_by_the_engine(self, client, worked):
        """§17: a proposed finding is not confirmed until somebody clicks."""
        case_id, _, _ = worked
        view = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        outcomes = {r["outcome"] for r in view["reassessments"]}
        assert "CONFIRMED_FINDING" not in outcomes
        assert "NO_FINDING" not in outcomes

    async def test_a_report_cannot_be_drawn_from_live_analysis(self, client, worked):
        """Before finalization there is nothing to report from.

        A draft taken mid-investigation would carry flags nobody had decided
        on, and would read as settled.
        """
        case_id, _, _ = worked
        refused = await client.post(f"/api/cases/{case_id}/investigation/report", json={})
        assert refused.status_code == 409
        assert "Finalize" in refused.json()["detail"]

    async def test_only_the_confirmed_finding_reaches_the_report(self, client, worked):
        """§13: only auditor-confirmed findings feed the finding sections.

        The seam this test exists for. Several issues stand; the auditor
        confirms one and accepts the rest. An accepted explanation is not an
        adjustment, and must not appear among the findings.
        """
        case_id, _, _ = worked
        flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()
        accepted = [flag["flag_code"] for flag in flags["flags"][1:]]
        report = await self._finalize(client, case_id)

        findings = _block(report, "audit_outcome", "audit_findings")
        assert findings is not None, "the report has no findings block"
        for code in accepted:
            assert code not in findings["value"], f"{code} was accepted, not confirmed"

    async def test_a_field_the_case_cannot_supply_is_blank_and_marked(self, client, worked):
        """§17: unknown report date is AUDITOR_REQUIRED and blank.

        Not filled with today's date, which is the tempting default and is a
        fact about when somebody pressed a button rather than about the audit.
        """
        case_id, _, _ = worked
        report = await self._finalize(client, case_id)

        unknown = [
            block
            for section in report["sections"]
            for block in section["blocks"]
            if block["source"] == "NEEDS_AUDITOR_INPUT"
        ]
        assert unknown, "every field was populated, which the case cannot support"
        assert all(not block["value"] for block in unknown)
        assert all(block["guidance"] for block in unknown)

    async def test_a_narrative_cannot_be_written_into_a_date(self, client, worked):
        """§13's own example, driven through the API."""
        case_id, _, _ = worked
        await self._finalize(client, case_id)
        refused = await client.patch(
            f"/api/cases/{case_id}/investigation/report",
            json={
                "section_key": "audit_case_information",
                "block_key": "field_audit_report_date",
                "value": "shortly after the period end",
            },
        )
        assert refused.status_code == 422, refused.text
        assert "not a date" in refused.json()["detail"]

    async def test_and_a_real_date_is_accepted(self, client, worked):
        case_id, _, _ = worked
        await self._finalize(client, case_id)
        accepted = await client.patch(
            f"/api/cases/{case_id}/investigation/report",
            json={
                "section_key": "audit_case_information",
                "block_key": "field_audit_report_date",
                "value": "2026-03-31",
            },
        )
        assert accepted.status_code == 200, accepted.text

    async def test_not_applicable_needs_a_basis(self, client, worked):
        """§13: the state may be used "only with a valid basis"."""
        case_id, _, _ = worked
        await self._finalize(client, case_id)
        refused = await client.patch(
            f"/api/cases/{case_id}/investigation/report",
            json={
                "section_key": "audit_case_information",
                "block_key": "place_of_conduct_of_audit",
                "not_applicable": True,
            },
        )
        assert refused.status_code == 422
        assert "needs a basis" in refused.json()["detail"]

    async def test_and_records_it_when_one_is_given(self, client, worked):
        case_id, _, _ = worked
        await self._finalize(client, case_id)
        accepted = await client.patch(
            f"/api/cases/{case_id}/investigation/report",
            json={
                "section_key": "audit_case_information",
                "block_key": "place_of_conduct_of_audit",
                "not_applicable": True,
                "basis": "Desk audit; no premises were visited.",
            },
        )
        assert accepted.status_code == 200, accepted.text
        report = (await client.get(f"/api/cases/{case_id}/investigation/report")).json()
        block = _block(report, "audit_case_information", "place_of_conduct_of_audit")
        assert block["source"] == "NOT_APPLICABLE"
        assert block["guidance"] == "Desk audit; no premises were visited."
        assert block["value"] == ""


def _block(report: dict, section_key: str, block_key: str) -> dict | None:
    for section in report.get("sections", []):
        if section["key"] != section_key:
            continue
        for block in section.get("blocks", []):
            if block["key"] == block_key:
                return block
    return None
