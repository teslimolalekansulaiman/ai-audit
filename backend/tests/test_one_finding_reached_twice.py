"""The same lines found by two checks are one finding on the screen.

Case 7's validation listed the twelve car rentals twice: "Recoverable VAT on a
blocked purchase" from the spec engine, and "Purchases whose description
suggests the input VAT is blocked" from the registry - the same twelve lines
and the same SAR 6,458.35, one after the other. The auditor asked whether it
was there twice. It was.

The screen folds a check under the cause above it when the two are about
exactly the same lines - so both sides of that comparison have to reach it:
each failing check with its lines, each cause with its own. A check reaching
some of the lines, or more, is a different finding and is left alone.

And beside it, a check whose figure holds only if its question is answered
one way - the same amount from two suppliers being one piece of work - kept
that figure, so the tile stops reading "none calculable" under a summary that
states it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.investigation.consolidation import ConsolidatedIssue
from app.investigation.enums import RuleCategory, RuleStatus, Severity
from app.investigation.models import RuleResult, SpecException
from app.investigation.service import _issue_out, _result_out

from .conftest import attach

D = Decimal


def _stored_result(**kw) -> RuleResult:
    fields = dict(
        id=uuid.uuid4(),
        rule_code="PR-XSP-001",
        rule_name="The same amount billed by two suppliers",
        category=RuleCategory.PURCHASE,
        status=RuleStatus.WARNING,
        severity=Severity.HIGH,
        records_evaluated=11,
        records_affected=3,
        unit="amount",
        amount_affected=None,
        vat_impact=None,
        conditional_vat=D("9641250.00"),
        metrics={},
        skipped_reason=None,
        summary="3 amount(s) billed by more than one supplier.",
        qualified_by=[],
        rested_on=[],
    )
    fields.update(kw)
    return RuleResult(**fields)


class TestWhatACheckCarriesToTheScreen:
    def test_a_conditional_figure_is_served_as_one(self):
        out = _result_out(_stored_result())
        assert out.vat_impact is None
        assert out.conditional_vat == D("9641250.00")

    def test_its_lines_travel_where_they_were_listed(self):
        lines = [str(uuid.uuid4()), str(uuid.uuid4())]
        assert _result_out(_stored_result(), lines).line_ids == lines

    def test_and_none_where_they_were_not(self):
        assert _result_out(_stored_result()).line_ids == []


def _member(row_id) -> SpecException:
    return SpecException(
        id=uuid.uuid4(),
        case_id=uuid.uuid4(),
        rule_id="VAT-MATH-011",
        evidence_ref="row:1",
        ordinal=0,
        phase=1,
        domain="VAT",
        description="Recoverable VAT on a blocked purchase",
        amount_sar=D("314.57"),
        severity=Severity.CRITICAL,
        required_documents=[],
        document_kind="PURCHASE_REGISTER",
        remediation="",
        detail={},
        row_id=row_id,
        status="OPEN",
        owner="",
        note="",
        still_present=True,
        first_seen_at=datetime.now(UTC),
        last_seen_at=datetime.now(UTC),
    )


def _cause(members) -> ConsolidatedIssue:
    return ConsolidatedIssue(
        key="VAT-MATH-011|PURCHASE_REGISTER",
        rule_id="VAT-MATH-011",
        domain="VAT",
        severity=Severity.CRITICAL,
        phase=1,
        description="Recoverable VAT on a blocked purchase",
        remediation="",
        required_documents=(),
        document_kind="PURCHASE_REGISTER",
        members=members,
    )


class TestWhatACauseCarries:
    def test_its_members_lines(self):
        rows = [uuid.uuid4(), uuid.uuid4()]
        out = _issue_out(_cause([_member(row) for row in rows]))
        assert sorted(out.line_ids) == sorted(str(row) for row in rows)

    def test_none_where_a_member_is_about_no_line(self):
        """A cause some of whose findings are about no line is not the same lines as anything."""
        out = _issue_out(_cause([_member(uuid.uuid4()), _member(None)]))
        assert out.line_ids == []


def _purchases() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Purchases"
    sheet.append(
        [
            "Invoice Number",
            "Invoice Date",
            "Supplier Name",
            "Supplier VAT Number",
            "Description",
            "Amount Excl VAT",
            "VAT Amount",
            "Total Incl VAT",
        ]
    )
    sheet.append(
        [
            "P-1",
            date(2025, 2, 3),
            "Supplier 1",
            "300000000000003",
            "Staff entertainment",
            2097.10,
            314.57,
            2411.67,
        ]
    )
    sheet.append(
        [
            "P-2",
            date(2025, 2, 9),
            "Supplier 1",
            "300000000000003",
            "Client entertainment",
            4450.00,
            667.50,
            5117.50,
        ]
    )
    sheet.append(
        ["P-3", date(2025, 2, 20), "Supplier 2", "300000000000011", "Office paper", 1000.00, 150.00, 1150.00]
    )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.anyio
class TestBothEnginesReachTheSameLines:
    """The blocked-expense pair on a register, end to end."""

    async def _round(self, client, case_id) -> None:
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", _purchases())
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

    async def test_the_check_and_the_cause_name_the_same_lines(self, client, case_id):
        await self._round(client, case_id)

        validation = (await client.get(f"/api/cases/{case_id}/investigation/validation")).json()
        checks = {r["rule_code"]: r for s in validation["sections"] for r in s["results"]}
        exceptions = (await client.get(f"/api/cases/{case_id}/investigation/exceptions")).json()
        causes = {issue["rule_id"]: issue for issue in exceptions["issues"]}

        indicator = checks["PR-BLK-001"]
        claimed = causes["VAT-MATH-011"]
        assert len(indicator["line_ids"]) == 2
        assert sorted(indicator["line_ids"]) == sorted(claimed["line_ids"])
